# -*- coding: utf-8 -*-
"""不需要 API Key / Gradio 的最小测试：人格配置与工具层。"""

from personas import PERSONAS, PERSONA_ORDER, build_system, persona_table
from tools import calculator, get_time


def main() -> None:
    assert len(PERSONAS) == 6
    assert set(PERSONAS) == set(PERSONA_ORDER)
    assert PERSONA_ORDER == ["善良", "邪恶", "俏皮", "知性", "专业", "中肯"]

    for name in PERSONA_ORDER:
        system = build_system(name, "测试知识：RAG 是检索增强生成。")
        assert name in system
        assert "测试知识" in system
        assert "安全底线" in system
        assert "get_time" in system
        assert "calculator" in system

    table = persona_table()
    for name in PERSONA_ORDER:
        assert name in table

    assert calculator("1+2*3") == "7"
    assert calculator("(10-4)/2") == "3"
    assert "计算失败" in calculator("__import__('os').system('dir')")
    assert "计算失败" in calculator("2**10")
    assert "计算失败" in calculator("1/0")
    assert "结果超出范围" in calculator("1e309")

    now = get_time()
    assert len(now) >= 16 and "-" in now and ":" in now

    print("all persona/tool tests passed")


if __name__ == "__main__":
    main()
