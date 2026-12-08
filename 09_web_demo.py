# -*- coding: utf-8 -*-
"""
Twins · 六人格 AI 助手

善良 / 邪恶 / 俏皮 / 知性 / 专业 / 中肯
同一套知识库（RAG）+ 工具（时间/计算器）+ 记忆，六种说话方式。

运行：
  python 09_web_demo.py
"""

import os

os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"

import json
import re
import sys

import numpy as np
import gradio as gr

from config import DEEPSEEK_MODEL, get_client
from personas import PERSONAS, PERSONA_ORDER, build_system, get_persona, persona_table
from tools import TOOL_DEFS, TOOL_FUNCS

MODEL = DEEPSEEK_MODEL
_client = None


def get_api_client():
    """延迟创建客户端：没有 Key 时界面仍能启动，第一次对话再提示配置。"""
    global _client
    if _client is None:
        _client = get_client()
    return _client


class KnowledgeBase:
    """小型 RAG：优先向量检索，模型不可用时回退到关键词重叠。"""

    def __init__(self, top_n: int = 3):
        self.top_n = top_n
        self.model = None
        self.paragraphs: list[str] = []
        self.vectors = None
        try:
            from sentence_transformers import SentenceTransformer
            print("加载向量模型 paraphrase-multilingual-MiniLM-L12-v2 ...")
            self.model = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
        except Exception as exc:
            print(f"向量模型不可用，使用关键词回退：{exc}")

    def load(self, filepath: str) -> None:
        with open(filepath, "r", encoding="utf-8") as f:
            text = f.read()
        self.paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
        if self.model is not None and self.paragraphs:
            try:
                self.vectors = self.model.encode(self.paragraphs, convert_to_numpy=True)
            except Exception as exc:
                print(f"向量化失败，使用关键词回退：{exc}")
                self.vectors = None

    @staticmethod
    def _bigrams(text: str) -> set[str]:
        text = "".join(ch.lower() for ch in text if ch.isalnum() or "一" <= ch <= "鿿")
        if len(text) < 2:
            return {text} if text else set()
        return {text[i:i + 2] for i in range(len(text) - 1)}

    def _lexical_search(self, query: str) -> list[str]:
        q = self._bigrams(query)
        if not q:
            return []
        scored = []
        for i, p in enumerate(self.paragraphs):
            d = self._bigrams(p)
            score = len(q & d) / max(1, len(q))
            if score > 0.05:
                scored.append((score, i))
        scored.sort(reverse=True)
        return [self.paragraphs[i] for _, i in scored[: self.top_n]]

    def search(self, query: str) -> list[str]:
        if not query.strip() or not self.paragraphs:
            return []
        if self.model is not None and self.vectors is not None:
            try:
                qvec = self.model.encode([query], convert_to_numpy=True)[0]
                qnorm = np.linalg.norm(qvec)
                if qnorm == 0:
                    return []
                sims = np.dot(self.vectors, qvec) / (
                    np.linalg.norm(self.vectors, axis=1) * qnorm
                )
                idx = np.argsort(sims)[::-1][: self.top_n]
                return [self.paragraphs[i] for i in idx]
            except Exception as exc:
                print(f"向量检索失败，使用关键词回退：{exc}")
        return self._lexical_search(query)


def _to_api_history(history) -> list[dict]:
    """兼容 Gradio 的 MessageDict / Message 对象，只保留 user/assistant。"""
    out = []
    for item in history or []:
        if isinstance(item, dict):
            role, content = item.get("role"), item.get("content")
        else:
            role, content = getattr(item, "role", None), getattr(item, "content", None)
        if role in ("user", "assistant") and content:
            out.append({"role": role, "content": str(content)})
    return out


def _clean_reply(reply: str | None) -> str:
    reply = (reply or "").strip()
    # 避免 Markdown 把 --- / *** 渲染成分隔线
    reply = re.sub(r"^\s*[-*]{3,}\s*$", "———", reply, flags=re.MULTILINE)
    return reply or "我暂时没有生成有效回复，请再问一次。"


def chat_fn(message: str, history, personality: str) -> str:
    """一条消息：检索知识 -> 组装人格 prompt -> 调模型 -> 处理工具调用。"""
    if not message.strip():
        return "你想聊点什么？"

    kb: KnowledgeBase = chat_fn.kb
    docs = kb.search(message)
    context = "\n\n".join(docs) if docs else "无相关资料"

    meta = get_persona(personality)
    system = build_system(personality, context)
    api_history = _to_api_history(history)
    messages = [{"role": "system", "content": system}] + api_history
    messages.append({"role": "user", "content": message})

    try:
        client = get_api_client()
    except Exception as exc:
        return f"配置还没完成：{exc}"

    try:
        for _ in range(3):
            response = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                tools=TOOL_DEFS,
                tool_choice="auto",
                temperature=meta.get("temperature", 0.6),
                max_tokens=700,
            )
            msg = response.choices[0].message

            if not msg.tool_calls:
                return _clean_reply(msg.content)

            # 把 assistant 的工具调用请求写回消息
            messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.function.name,
                            "arguments": call.function.arguments,
                        },
                    }
                    for call in msg.tool_calls
                ],
            })

            for call in msg.tool_calls:
                fn = TOOL_FUNCS.get(call.function.name)
                if fn is None:
                    result = f"未知工具：{call.function.name}"
                else:
                    try:
                        args = json.loads(call.function.arguments or "{}")
                        result = fn(**args)
                    except Exception as exc:
                        result = f"工具调用失败：{exc}"
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": str(result),
                })

        return "工具调用次数过多，先给你一个结论：请补充关键信息，我再继续。"
    except Exception as exc:
        return f"调用模型失败：{exc}"


def persona_card(name: str) -> str:
    meta = get_persona(name)
    name = name if name in PERSONAS else "善良"
    return f"""<div id="persona-card" style="border-left:4px solid {meta['color']};">
  <div class="pc-eyebrow">当前人格</div>
  <div class="pc-name">{meta['emoji']} {name}</div>
  <div class="pc-tag">{meta['tagline']}</div>
  <div class="pc-for">适合：{meta['best_for']}</div>
</div>"""


def prompt_preview(name: str) -> str:
    return build_system(name, "（这里会放检索到的知识片段）")


def build_demo(kb: KnowledgeBase):
    chat_fn.kb = kb

    with gr.Blocks(title="Twins · 六人格 AI 助手") as demo:
        gr.HTML("""
<div id="twins-header">
  <div class="twins-badge">RAG · TOOLS · MEMORY</div>
  <h1>Twins · 六人格 AI 助手</h1>
  <p>同一套知识库与工具，六种说话方式。切换人格，看同一个问题如何被温柔、毒舌、俏皮、知性、专业、中肯地回答。</p>
</div>
""")

        personality = gr.State("善良")

        with gr.Row():
            with gr.Column(scale=3):
                chatbot = gr.Chatbot(
                    label="对话",
                    height=560,
                    placeholder="输入消息开始……",
                    feedback_options=None,
                )
                msg = gr.Textbox(
                    label="输入你的消息",
                    placeholder="例如：RAG 是什么？帮我算一下 128*6。",
                    lines=2,
                )
                with gr.Row():
                    send = gr.Button("发送", variant="primary")
                    hello_btn = gr.Button("你好！")
                    clear = gr.Button("清空对话")
                gr.Markdown(
                    "工具：时间 / 计算器 · 知识：RAG · 记忆：服务端单会话 · "
                    "切换人格后历史保留，想重新开始点「清空对话」。"
                )

            with gr.Column(scale=2, elem_id="persona-panel"):
                gr.Markdown("### 选择人格")
                persona_buttons = {}
                for row_names in (PERSONA_ORDER[:3], PERSONA_ORDER[3:]):
                    with gr.Row():
                        for name in row_names:
                            persona_buttons[name] = gr.Button(
                                f"{PERSONAS[name]['emoji']} {name}",
                                size="sm",
                                min_width=0,
                                scale=1,
                                variant="primary" if name == "善良" else "secondary",
                            )

                mode_card = gr.HTML(persona_card("善良"))

                with gr.Accordion("人格说明", open=False):
                    gr.Markdown(persona_table())

                with gr.Accordion("当前人格 System Prompt", open=False):
                    prompt_box = gr.Textbox(
                        value=prompt_preview("善良"),
                        lines=16,
                        interactive=False,
                        label="可复制到其他模型使用",
                    )

                gr.Markdown(
                    "「邪恶」是毒舌吐槽风格：吐槽观点和现象，不攻击用户身份；"
                    "所有人格共享不编造、不伤害、不违法的安全底线。"
                )

        # --- 事件处理 ---
        def respond(message, chat_history, personality_val):
            if not message or not message.strip():
                return chat_history, ""
            reply = chat_fn(message, chat_history, personality_val)
            new_history = list(chat_history) if chat_history else []
            new_history.append({"role": "user", "content": message})
            new_history.append({"role": "assistant", "content": reply})
            respond.memory = new_history
            return new_history, ""

        def clear_history():
            respond.memory = []
            return [], ""

        def select_persona(name):
            name = name if name in PERSONAS else "善良"
            updates = [
                gr.update(variant="primary" if key == name else "secondary")
                for key in PERSONA_ORDER
            ]
            return (name, persona_card(name), prompt_preview(name), *updates)

        # 初始记忆
        respond.memory = []

        send.click(respond, [msg, chatbot, personality], [chatbot, msg])
        msg.submit(respond, [msg, chatbot, personality], [chatbot, msg])
        hello_btn.click(
            lambda h, p: respond("你好！", h, p),
            [chatbot, personality],
            [chatbot, msg],
        )
        clear.click(clear_history, outputs=[chatbot, msg])

        # 页面加载时恢复本轮记忆（刷新不丢）
        demo.load(lambda: respond.memory, outputs=[chatbot])

        persona_outputs = [personality, mode_card, prompt_box, *persona_buttons.values()]
        for name, btn in persona_buttons.items():
            btn.click(lambda n=name: select_persona(n), outputs=persona_outputs)

    return demo


CSS = """
.gradio-container { max-width: 1280px !important; }
#twins-header {
  padding: 20px 24px; border-radius: 18px; margin-bottom: 14px;
  background: radial-gradient(120% 160% at 0% 0%, #1e3a8a 0%, #0f172a 55%, #0b1220 100%);
  color: #fff; box-shadow: 0 18px 40px rgba(15, 23, 42, .18);
}
#twins-header .twins-badge {
  display: inline-block; font-size: 10px; letter-spacing: .14em;
  color: #93c5fd; border: 1px solid rgba(147,197,253,.35);
  padding: 4px 8px; border-radius: 999px; margin-bottom: 10px;
}
#twins-header h1 { margin: 0; font-size: 27px; letter-spacing: -.03em; color: #ffffff !important; }
#twins-header p { margin: 7px 0 0; max-width: 820px; font-size: 13px; line-height: 1.55; color: rgba(255,255,255,.78) !important; }
#persona-panel { padding: 4px 0; }
#persona-panel button { border-radius: 12px !important; }
.queue-status, .progress-text { display: none !important; }
#persona-card {
  margin: 8px 0 10px; padding: 12px 14px; border-radius: 14px;
  background: #f8fafc; border: 1px solid #e2e8f0;
}
#persona-card .pc-eyebrow { font-size: 10px; letter-spacing: .08em; color: #64748b; }
#persona-card .pc-name { font-size: 20px; font-weight: 700; margin: 2px 0; color: #0f172a; }
#persona-card .pc-tag { font-size: 13px; color: #334155; }
#persona-card .pc-for { font-size: 11px; color: #64748b; margin-top: 6px; }
"""


def main():
    print("加载知识库...")
    kb = KnowledgeBase()
    script_dir = os.path.dirname(os.path.abspath(__file__))
    kb.load(os.path.join(script_dir, "knowledge.txt"))
    print("知识库就绪")
    demo = build_demo(kb)

    app_password = os.getenv("TWINS_PASSWORD", "demo2026") or "demo2026"
    print(f"启动：http://127.0.0.1:7860  （用户名：访客，密码：{'*' * len(app_password)}）")
    demo.launch(
        server_name="0.0.0.0",
        auth=("访客", app_password),
        theme=gr.themes.Soft(primary_hue="blue", neutral_hue="slate"),
        css=CSS,
    )


if __name__ == "__main__":
    main()
