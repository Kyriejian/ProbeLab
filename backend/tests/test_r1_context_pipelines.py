import asyncio

from app.agents.context import compact_messages, compact_messages_smart, history_messages
from app.agents.pipelines import CORE_MODE_IDS, get_mode, list_modes, resolve_mode_id


def _materials_history():
    return [
        {
            "role": "user",
            "content": (
                "研究目标：评估 Fe-N-C 催化剂对染料废水的降解动力学，并建立 AI 预测模型。"
                "硬约束：材料与化工表征必须绑定原始数据；模型结论不能超过数据支持范围。"
            ),
            "metadata": {"attachments": ["data/catalyst_degradation_kinetics.csv", "results/XPS_Fe2p.xlsx"]},
            "parts": [],
        },
        {
            "role": "assistant",
            "content": (
                "检索到 Wang et al. (2024), DOI: 10.1021/acs.est.3c01234；Li et al. (2023), "
                "DOI 10.1016/j.apcatb.2024.124567；Smith et al. (2020), DOI:10.1038/s41586-020-2649-2。"
                "另有 arXiv:2401.01234、PMID:12345678 与 @article{Chen2023Catalysis, title={Catalysis}}。"
            ),
            "metadata": {},
            "parts": [
                {"type": "artifact", "path": "figures/xrd_pattern.svg", "name": "xrd_pattern.svg"},
                {"type": "artifact", "path": "scripts/train_qsar.py", "name": "train_qsar.py"},
            ],
        },
        {
            "role": "user",
            "content": (
                "关键结果：R²=0.994, RMSE=0.021, MAE=0.018\n"
                "关键表征：p<0.001, 2.4 eV, 1087 cm⁻¹, 15 mg/L, accuracy=0.92\n"
                "失败模型：RandomForest 在 XPS 特征上报错；根因是缺失列名。\n"
                "待验证假设：活性位点来自 Fe-N4，而不是单纯比表面积。"
            ),
            "metadata": {"attachments": ["paper/main.tex", "figures/mechanism.png"]},
            "parts": [],
        },
    ]


def test_structured_compaction_preserves_scientific_anchors():
    summary = compact_messages(_materials_history())

    for anchor in (
        "10.1021/acs.est.3c01234",
        "10.1016/j.apcatb.2024.124567",
        "10.1038/s41586-020-2649-2",
        "arXiv:2401.01234",
        "PMID:12345678",
        "Chen2023Catalysis",
        "data/catalyst_degradation_kinetics.csv",
        "results/XPS_Fe2p.xlsx",
        "figures/xrd_pattern.svg",
        "scripts/train_qsar.py",
        "paper/main.tex",
        "figures/mechanism.png",
        "R²=0.994",
        "p<0.001",
        "2.4 eV",
        "1087 cm⁻¹",
        "15 mg/L",
        "accuracy=0.92",
        "失败模型：RandomForest 在 XPS 特征上报错；根因是缺失列名。",
        "待验证假设：活性位点来自 Fe-N4，而不是单纯比表面积。",
    ):
        assert anchor in summary
    assert "[确定性科研上下文压缩]" in summary
    assert all(title in summary for title in ("研究目标与硬约束", "已检索与引用文献锚点", "近期对话脉络"))


def test_smart_compaction_restores_anchors_omitted_by_llm():
    calls = []

    async def fake_llm(prompt):
        calls.append(prompt)
        return "### 研究目标与硬约束\n只保留了一个结论。"

    summary = asyncio.run(compact_messages_smart(_materials_history(), fake_llm))

    assert calls and "六个槽位" in calls[0]
    assert "[LLM科研上下文压缩]" in summary
    assert "10.1021/acs.est.3c01234" in summary
    assert "data/catalyst_degradation_kinetics.csv" in summary
    assert "R²=0.994" in summary
    assert "失败模型：RandomForest 在 XPS 特征上报错；根因是缺失列名。" in summary


def test_long_history_uses_structured_compaction():
    messages = _materials_history() * 4
    compacted = history_messages(messages, context_window=500, reserved_chars=0)
    assert compacted and compacted[0]["role"] == "assistant"
    assert "[确定性科研上下文压缩]" in compacted[0]["content"]
    assert "10.1038/s41586-020-2649-2" in compacted[0]["content"]


def test_core_modes_and_all_legacy_aliases():
    modes = list_modes()
    assert [mode["id"] for mode in modes] == CORE_MODE_IDS
    assert all(mode["is_core"] for mode in modes)
    assert all("aliases" in mode and mode["output_contract"] for mode in modes)

    expected = {
        "auto_pilot": "auto",
        "deep_survey": "literature_research",
        "idea_spark": "gap_hypothesis",
        "method_design": "gap_hypothesis",
        "auto_experiment": "data_experiment",
        "data_analysis": "data_experiment",
        "reproduce_paper": "verify_manuscript",
        "deep_tutor": "literature_research",
        "draw_plot": "data_experiment",
    }
    for legacy_id, canonical_id in expected.items():
        assert resolve_mode_id(legacy_id) == canonical_id
        assert get_mode(legacy_id)["id"] == canonical_id

    legacy_modes = list_modes(include_legacy=True)
    assert len(legacy_modes) == len(CORE_MODE_IDS) + len(expected)
    assert {mode["id"] for mode in legacy_modes[-len(expected):]} == set(expected)
