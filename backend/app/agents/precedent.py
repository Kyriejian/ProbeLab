"""Library-grounded research gap extraction and Owl-style mandatory precedent checker."""
from __future__ import annotations

import inspect
import json
import re
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

from .. import config as app_config
from .. import storage
from ..config import load_config
from . import lit_library, literature, privacy
from .llm_client import complete_chat
from .tools import ToolExecutor

DEFAULT_PRECEDENT_SOURCES: tuple[str, ...] = ("OpenAlex", "arXiv", "PubMed", "EuropePMC")

EMPTY_LIBRARY_WARNING = (
    "当前项目文献库为空，请先自动检索建库或上传本地 PDF 后再挖掘研究空白。"
)
GAP_MODEL_REQUIRED_MSG = (
    "深度跨文献空白综合需要配置可用大模型，当前仅展示文献库中已核验的局限性原文摘录。"
)
LOCAL_ONLY_PRECEDENT_WARNING = (
    "纯本地隐私模式已拦截外网反查新，仅完成项目文献库内查重。"
)

VALID_GAP_TYPES: frozenset[str] = frozenset(
    {"limitation", "contradiction", "scale_or_domain", "methodology"}
)

VERDICT_LABELS: dict[str, str] = {
    "high_novelty": "高新颖性",
    "partial_overlap": "部分重合需聚焦差异",
    "likely_duplicate": "疑似撞车",
    "insufficient_evidence": "检索证据不足",
}

_LIMITATION_COLUMN_RE = re.compile(
    r"(?:主要局限性|局限性|局限|不足|挑战|缺点|limitation|weakness|drawback|challenge)",
    re.I,
)
_LIMITATION_SENTENCE_RE = re.compile(
    r"(?:limitation|future\s+work|drawback|challenge|overfit\w*|deactivat\w*|leach\w*|"
    r"instabilit\w*|bottleneck|shortcoming|remain\w*\s+(?:unclear|challenging|limited)|"
    r"局限|不足|挑战|失活|过拟合|浸出|稳定性差|瓶颈)",
    re.I,
)

# Deterministic cross-lingual domain term dictionary:
# (zh_term, canonical_en, facet, aliases)
# Ordered longest-first at lookup time so compound phrases match before fragments.
_ZH_DOMAIN_TERMS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("单原子铁催化剂", "Fe single atom catalyst", "system", ("fe", "iron", "single atom", "single-atom", "fe-n-c", "fe-n4", "sac", "catalyst", "单原子铁")),
    ("单原子钴催化剂", "Co single atom catalyst", "system", ("co", "cobalt", "single atom", "single-atom", "co-n-c", "sac", "catalyst", "单原子钴")),
    ("单原子镍催化剂", "Ni single atom catalyst", "system", ("ni", "nickel", "single atom", "single-atom", "ni-n-c", "sac", "catalyst", "单原子镍")),
    ("单原子铜催化剂", "Cu single atom catalyst", "system", ("cu", "copper", "single atom", "single-atom", "cu-n-c", "sac", "catalyst", "单原子铜")),
    ("单原子催化剂", "single atom catalyst", "system", ("single atom", "single-atom", "single-site", "atomically dispersed", "sac", "sacs", "catalyst", "单原子")),
    ("铁单原子", "Fe single atom", "system", ("fe", "iron", "single atom", "single-atom", "fe-n-c", "fe-n4", "sac", "铁单原子")),
    ("钴单原子", "Co single atom", "system", ("co", "cobalt", "single atom", "single-atom", "co-n-c", "sac", "钴单原子")),
    ("单原子铁", "Fe single atom", "system", ("fe", "iron", "single atom", "single-atom", "fe-n-c", "fe-n4", "sac", "单原子铁")),
    ("单原子", "single atom", "system", ("single atom", "single-atom", "single-site", "atomically dispersed", "sac", "单原子")),
    ("金属有机框架", "MOF", "system", ("mof", "mofs", "metal-organic framework", "metal organic framework", "金属有机框架")),
    ("共价有机框架", "COF", "system", ("cof", "cofs", "covalent organic framework", "covalent organic frameworks", "共价有机框架")),
    ("钙钛矿", "perovskite", "system", ("perovskite", "perovskites", "钙钛矿")),
    ("氮化碳", "g-C3N4", "system", ("g-c3n4", "c3n4", "carbon nitride", "graphitic carbon nitride", "氮化碳")),
    ("二氧化钛", "TiO2", "system", ("tio2", "titanium dioxide", "titania", "二氧化钛")),
    ("碳纳米管", "carbon nanotube", "system", ("carbon nanotube", "carbon nanotubes", "cnt", "cnts", "碳纳米管")),
    ("石墨烯", "graphene", "system", ("graphene", "rgo", "graphene oxide", "石墨烯")),
    ("生物炭", "biochar", "system", ("biochar", "pyrochar", "生物炭")),
    ("多孔碳", "porous carbon", "system", ("porous carbon", "activated carbon", "多孔碳")),
    ("氮掺杂", "nitrogen-doped", "system", ("nitrogen-doped", "n-doped", "nitrogen doping", "氮掺杂")),
    ("氧空位", "oxygen vacancy", "system", ("oxygen vacancy", "oxygen vacancies", "氧空位")),
    ("异质结", "heterojunction", "system", ("heterojunction", "heterostructure", "异质结")),
    ("水滑石", "layered double hydroxide", "system", ("layered double hydroxide", "ldh", "ldhs", "水滑石")),
    ("纳米酶", "nanozyme", "system", ("nanozyme", "nanozymes", "纳米酶")),
    ("量子点", "quantum dot", "system", ("quantum dot", "quantum dots", "qds", "量子点")),
    ("水凝胶", "hydrogel", "system", ("hydrogel", "hydrogels", "水凝胶")),
    ("沸石", "zeolite", "system", ("zeolite", "zeolites", "沸石")),
    ("锂离子电池", "lithium-ion battery", "system", ("lithium-ion battery", "lithium ion battery", "lib", "libs", "锂离子电池")),
    ("钠离子电池", "sodium-ion battery", "system", ("sodium-ion battery", "sodium ion battery", "sib", "钠离子电池")),
    ("固态电池", "solid-state battery", "system", ("solid-state battery", "solid state battery", "solid electrolyte", "固态电池")),
    ("超级电容器", "supercapacitor", "system", ("supercapacitor", "supercapacitors", "超级电容器")),
    ("燃料电池", "fuel cell", "system", ("fuel cell", "fuel cells", "pemfc", "燃料电池")),
    ("太阳能电池", "solar cell", "system", ("solar cell", "solar cells", "photovoltaic", "太阳能电池")),
    ("催化剂", "catalyst", "system", ("catalyst", "catalysts", "catalytic", "catalysis", "催化剂")),
    ("图神经网络", "graph neural network", "method", ("graph neural network", "graph neural networks", "gnn", "gnns", "mpnn", "图神经网络")),
    ("分子动力学", "molecular dynamics", "method", ("molecular dynamics", "md simulation", "ab initio molecular dynamics", "分子动力学")),
    ("密度泛函理论", "density functional theory", "method", ("density functional theory", "dft", "first-principles", "密度泛函理论")),
    ("过一硫酸盐", "peroxymonosulfate", "method", ("peroxymonosulfate", "pms", "oxone", "hso5", "过一硫酸盐")),
    ("过硫酸盐", "persulfate", "method", ("persulfate", "peroxydisulfate", "pds", "peroxymonosulfate", "pms", "过硫酸盐")),
    ("过氧化氢", "hydrogen peroxide", "method", ("hydrogen peroxide", "h2o2", "过氧化氢")),
    ("类芬顿", "Fenton-like", "method", ("fenton-like", "fenton", "类芬顿")),
    ("芬顿", "Fenton", "method", ("fenton", "fenton-like", "photo-fenton", "芬顿")),
    ("压电光催化", "piezo-photocatalysis", "method", ("piezo-photocatalysis", "piezoelectric", "photocatalysis", "压电光催化")),
    ("压电催化", "piezocatalysis", "method", ("piezocatalysis", "piezoelectric", "压电催化")),
    ("压电", "piezoelectric", "method", ("piezoelectric", "piezocatalysis", "压电")),
    ("光电催化", "photoelectrocatalysis", "method", ("photoelectrocatalysis", "photoelectrochemical", "光电催化")),
    ("光催化", "photocatalysis", "method", ("photocatalysis", "photocatalytic", "photocatalyst", "光催化")),
    ("电催化", "electrocatalysis", "method", ("electrocatalysis", "electrocatalytic", "electrocatalyst", "电催化")),
    ("热催化", "thermocatalysis", "method", ("thermocatalysis", "thermal catalysis", "热催化")),
    ("单线态氧", "singlet oxygen", "method", ("singlet oxygen", "1o2", "non-radical", "单线态氧")),
    ("非自由基", "non-radical", "method", ("non-radical", "nonradical", "singlet oxygen", "electron transfer", "非自由基")),
    ("活化", "activation", "method", ("activation", "activate", "activating", "activated", "活化")),
    ("机器学习", "machine learning", "method", ("machine learning", "ml", "机器学习")),
    ("深度学习", "deep learning", "method", ("deep learning", "neural network", "深度学习")),
    ("强化学习", "reinforcement learning", "method", ("reinforcement learning", "rl", "强化学习")),
    ("对比学习", "contrastive learning", "method", ("contrastive learning", "self-supervised", "对比学习")),
    ("迁移学习", "transfer learning", "method", ("transfer learning", "domain adaptation", "迁移学习")),
    ("联邦学习", "federated learning", "method", ("federated learning", "联邦学习")),
    ("扩散模型", "diffusion model", "method", ("diffusion model", "diffusion models", "denoising diffusion", "扩散模型")),
    ("大语言模型", "large language model", "method", ("large language model", "large language models", "llm", "llms", "大语言模型")),
    ("注意力机制", "attention mechanism", "method", ("attention", "self-attention", "transformer", "注意力机制")),
    ("分子对接", "molecular docking", "method", ("molecular docking", "docking", "分子对接")),
    ("单细胞测序", "single-cell RNA-seq", "method", ("single-cell", "scrna-seq", "single-cell rna", "单细胞测序")),
    ("基因编辑", "gene editing", "method", ("gene editing", "crispr", "cas9", "cas13", "基因编辑")),
    ("高级氧化", "advanced oxidation", "method", ("advanced oxidation", "aop", "aops", "高级氧化")),
    ("析氢反应", "hydrogen evolution reaction", "task", ("hydrogen evolution", "her", "water splitting", "析氢")),
    ("析氢", "hydrogen evolution", "task", ("hydrogen evolution", "her", "water splitting", "析氢")),
    ("析氧反应", "oxygen evolution reaction", "task", ("oxygen evolution", "oer", "water oxidation", "析氧")),
    ("析氧", "oxygen evolution", "task", ("oxygen evolution", "oer", "析氧")),
    ("氧还原反应", "oxygen reduction reaction", "task", ("oxygen reduction", "orr", "氧还原")),
    ("氧还原", "oxygen reduction", "task", ("oxygen reduction", "orr", "氧还原")),
    ("二氧化碳还原", "CO2 reduction", "task", ("co2 reduction", "co2rr", "carbon dioxide reduction", "二氧化碳还原")),
    ("氮还原", "nitrogen reduction", "task", ("nitrogen reduction", "nrr", "ammonia synthesis", "氮还原")),
    ("双酚A", "bisphenol A", "task", ("bisphenol a", "bisphenol", "bpa", "双酚a")),
    ("磺胺甲恶唑", "sulfamethoxazole", "task", ("sulfamethoxazole", "smx", "antibiotic", "磺胺甲恶唑")),
    ("四环素", "tetracycline", "task", ("tetracycline", "tc", "antibiotic", "四环素")),
    ("有机污染物", "organic pollutants", "task", ("organic pollutant", "organic pollutants", "micropollutant", "pollutant", "contaminant", "有机污染物")),
    ("污染物", "pollutants", "task", ("pollutant", "pollutants", "contaminant", "contaminants", "污染物")),
    ("抗生素", "antibiotic", "task", ("antibiotic", "antibiotics", "tetracycline", "sulfamethoxazole", "ciprofloxacin", "抗生素")),
    ("降解", "degradation", "task", ("degradation", "degrade", "degrading", "degraded", "removal", "mineralization", "降解")),
    ("吸附", "adsorption", "task", ("adsorption", "adsorb", "adsorbent", "sorption", "吸附")),
    ("废水处理", "wastewater treatment", "task", ("wastewater", "water treatment", "effluent", "废水")),
    ("水处理", "water treatment", "task", ("water treatment", "wastewater", "water purification", "水处理")),
    ("蛋白质折叠", "protein folding", "task", ("protein folding", "structure prediction", "蛋白质折叠")),
    ("药物发现", "drug discovery", "task", ("drug discovery", "drug design", "virtual screening", "药物发现")),
    ("肿瘤免疫", "cancer immunotherapy", "task", ("cancer immunotherapy", "tumor immunity", "immunotherapy", "肿瘤免疫")),
    ("生物传感", "biosensing", "task", ("biosensor", "biosensing", "sensor", "detection", "生物传感")),
    ("稳定性", "stability", "task", ("stability", "stable", "durability", "degradation", "稳定性")),
    ("预测", "prediction", "task", ("prediction", "predict", "forecasting", "预测")),
    ("检测", "detection", "task", ("detection", "detect", "sensing", "sensor", "检测")),
)

# English phrase / synonym canonicalizer for concept extraction & overlap scoring:
# (canonical, facet, weight, aliases)
_EN_CONCEPT_CATALOG: tuple[tuple[str, str, float, tuple[str, ...]], ...] = (
    ("single atom", "system", 1.5, ("single-atom", "single atom", "single-site", "atomically dispersed", "sac", "sacs", "单原子")),
    ("peroxymonosulfate", "method", 1.5, ("peroxymonosulfate", "pms", "oxone", "hso5", "过一硫酸盐")),
    ("persulfate", "method", 1.35, ("persulfate", "peroxydisulfate", "pds", "过硫酸盐")),
    ("bisphenol a", "task", 1.45, ("bisphenol a", "bisphenol", "bpa", "双酚a")),
    ("organic pollutants", "task", 1.3, ("organic pollutant", "organic pollutants", "micropollutant", "micropollutants", "emerging contaminant", "emerging contaminants", "有机污染物")),
    ("hydrogen evolution", "task", 1.45, ("hydrogen evolution", "her", "water splitting", "析氢")),
    ("oxygen evolution", "task", 1.45, ("oxygen evolution", "oer", "析氧")),
    ("oxygen reduction", "task", 1.45, ("oxygen reduction", "orr", "氧还原")),
    ("co2 reduction", "task", 1.45, ("co2 reduction", "co2rr", "carbon dioxide reduction", "二氧化碳还原")),
    ("graph neural network", "method", 1.5, ("graph neural network", "graph neural networks", "gnn", "gnns", "图神经网络")),
    ("molecular dynamics", "method", 1.45, ("molecular dynamics", "md simulation", "md simulations", "分子动力学")),
    ("density functional theory", "method", 1.35, ("density functional theory", "dft", "first-principles", "密度泛函理论")),
    ("metal-organic framework", "system", 1.45, ("metal-organic framework", "metal-organic frameworks", "metal organic framework", "mof", "mofs", "金属有机框架")),
    ("covalent organic framework", "system", 1.45, ("covalent organic framework", "covalent organic frameworks", "cof", "cofs", "共价有机框架")),
    ("singlet oxygen", "method", 1.35, ("singlet oxygen", "1o2", "单线态氧")),
    ("non-radical", "method", 1.25, ("non-radical", "nonradical", "非自由基")),
    ("advanced oxidation", "method", 1.25, ("advanced oxidation", "aop", "aops", "高级氧化")),
    ("machine learning", "method", 1.25, ("machine learning", "机器学习")),
    ("deep learning", "method", 1.25, ("deep learning", "深度学习")),
    ("large language model", "method", 1.4, ("large language model", "large language models", "llm", "llms", "大语言模型")),
    ("diffusion model", "method", 1.4, ("diffusion model", "diffusion models", "扩散模型")),
    ("quantum dot", "system", 1.45, ("quantum dot", "quantum dots", "量子点")),
    ("layered double hydroxide", "system", 1.45, ("layered double hydroxide", "ldh", "ldhs", "水滑石")),
    ("carbon nanotube", "system", 1.4, ("carbon nanotube", "carbon nanotubes", "cnt", "cnts", "碳纳米管")),
    ("water treatment", "task", 1.15, ("water treatment", "wastewater", "wastewater treatment", "水处理", "废水")),
    ("drug discovery", "task", 1.35, ("drug discovery", "drug design", "药物发现")),
    ("protein folding", "task", 1.4, ("protein folding", "蛋白质折叠")),
    ("solid-state battery", "system", 1.45, ("solid-state battery", "solid state battery", "固态电池")),
    ("lithium-ion battery", "system", 1.4, ("lithium-ion battery", "lithium ion battery", "锂离子电池")),
    ("solar cell", "system", 1.35, ("solar cell", "solar cells", "太阳能电池")),
    ("fuel cell", "system", 1.35, ("fuel cell", "fuel cells", "燃料电池")),
    ("photocatalysis", "method", 1.3, ("photocatalysis", "photocatalytic", "photocatalyst", "光催化")),
    ("electrocatalysis", "method", 1.3, ("electrocatalysis", "electrocatalytic", "electrocatalyst", "电催化")),
    ("piezoelectric", "method", 1.35, ("piezoelectric", "piezocatalysis", "piezo-photocatalysis", "压电")),
    ("fenton", "method", 1.35, ("fenton", "fenton-like", "photo-fenton", "芬顿", "类芬顿")),
    ("degradation", "task", 1.0, ("degradation", "degrade", "degrading", "degraded", "removal", "降解")),
    ("adsorption", "task", 1.15, ("adsorption", "adsorb", "adsorbing", "adsorbent", "吸附")),
    ("activation", "method", 0.85, ("activation", "activate", "activating", "activated", "活化")),
    ("catalyst", "system", 0.85, ("catalyst", "catalysts", "catalytic", "catalysis", "催化剂")),
    ("antibiotic", "task", 1.35, ("antibiotic", "antibiotics", "tetracycline", "sulfamethoxazole", "ciprofloxacin", "抗生素")),
    ("perovskite", "system", 1.45, ("perovskite", "perovskites", "钙钛矿")),
)

_EN_STOPWORDS: frozenset[str] = frozenset(
    {
        "a", "an", "the", "and", "or", "for", "of", "in", "on", "to", "by", "with",
        "from", "at", "as", "into", "via", "using", "use", "used", "based", "under",
        "over", "toward", "towards", "through", "between", "within", "without", "across",
        "is", "are", "was", "were", "be", "been", "being", "can", "could", "will", "would",
        "should", "may", "might", "that", "this", "these", "those", "their", "its", "our",
        "we", "it", "they", "such", "more", "most", "very", "high", "highly", "low", "new",
        "novel", "efficient", "effective", "improved", "enhanced", "rapid", "fast", "real",
        "time", "study", "studies", "research", "approach", "strategy", "method", "methods",
        "system", "systems", "design", "development", "application", "applications", "effect",
        "effects", "performance", "analysis", "evaluation", "mechanism", "mechanisms",
        "process", "processes", "material", "materials", "combined", "combining", "driven",
        "assisted", "mediated", "enabled", "autonomous",
    }
)

_METHOD_HINTS: frozenset[str] = frozenset(
    {
        "xps", "dft", "xrd", "tem", "sem", "xas", "exafs", "xanes", "epr", "esr",
        "raman", "ftir", "nmr", "lc-ms", "gc-ms", "pms", "pds", "fenton", "aop",
        "gnn", "cnn", "rnn", "llm", "pinn", "vae", "gan", "transformer", "bert",
        "pyrolysis", "hydrothermal", "solvothermal", "electrodeposition", "annealing",
        "doping", "simulation", "modeling", "modelling", "learning", "optimization",
        "catalysis", "photocatalysis", "electrocatalysis", "piezocatalysis", "activation",
        "oxidation", "reduction", "spectroscopy", "diffraction", "microscopy",
    }
)

_TASK_HINTS: frozenset[str] = frozenset(
    {
        "degradation", "removal", "adsorption", "detection", "sensing", "biosensor",
        "sensor", "prediction", "classification", "generation", "synthesis", "screening",
        "diagnosis", "therapy", "treatment", "pollutant", "pollutants", "contaminant",
        "contaminants", "antibiotic", "antibiotics", "bisphenol", "bpa", "wastewater",
        "her", "oer", "orr", "co2rr", "nrr", "stability", "selectivity", "efficiency",
        "storage", "conversion", "capture", "separation", "recovery", "biofilm",
        "spore", "spores", "imaging", "delivery",
    }
)

_HYPHENATED_TOKEN_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+\b")
_MULTIWORD_ENTITY_RE = re.compile(
    r"\b(?:bisphenol|vitamin|hepatitis|influenza|type|phase|protein|factor|group)\s+[A-Z0-9]{1,3}\b",
    re.I,
)
_EN_WORD_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9]{1,}\b")
_ZH_SEGMENT_RE = re.compile(r"[\u4e00-\u9fff]{2,}")


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _normalize_doi(raw: Any) -> str:
    text = re.sub(
        r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)",
        "",
        _clean_text(raw),
        flags=re.I,
    ).rstrip(".,;)]")
    return text.lower() if re.fullmatch(r"10\.\d{4,9}/\S+", text) else ""


def _title_key(value: Any) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", _clean_text(value).casefold())


def _has_configured_model() -> bool:
    cfg = load_config()
    model = cfg.chat
    if cfg.privacy.mode == "local_only" and not privacy.is_local_url(model.base_url):
        return False
    return bool(str(model.api_key or "").strip()) or privacy.is_local_url(model.base_url)


async def _invoke_llm(llm_fn: Callable[[str], Any], prompt: str) -> str:
    response = llm_fn(prompt)
    if inspect.isawaitable(response):
        response = await response
    if isinstance(response, dict):
        response = response.get("text") or response.get("content") or response
    return str(response or "").strip()


async def _configured_llm(project_id: str, prompt: str, system_prompt: str) -> str | None:
    if not _has_configured_model():
        return None
    cfg = load_config()
    try:
        response = await complete_chat(
            cfg=cfg.chat,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            max_tokens=3200,
            stream=False,
            usage_purpose="precedent_and_gap",
            usage_project_id=project_id,
        )
        return response.text.strip()
    except Exception:
        return None


def _parse_json_response(text: str, fallback: Any) -> Any:
    raw = str(text or "").strip()
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        pass
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", raw, flags=re.I)
    if match:
        try:
            return json.loads(match.group(1))
        except (TypeError, ValueError):
            pass
    start_candidates = [idx for idx in (raw.find("{"), raw.find("[")) if idx >= 0]
    if start_candidates:
        start = min(start_candidates)
        end = max(raw.rfind("}"), raw.rfind("]"))
        if end > start:
            try:
                return json.loads(raw[start : end + 1])
            except (TypeError, ValueError):
                pass
    return fallback


def _split_sentences(text: str) -> list[str]:
    """Split chunk text into readable sentences without breaking decimal numbers or abbreviations."""
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []
    out: list[str] = []
    for paragraph in normalized.split("\n"):
        para = _clean_text(paragraph)
        if not para:
            continue
        parts = re.split(
            r"(?<=[。！？；!?])|(?<!\bFig)(?<!\bEq)(?<!\bal)(?<!\bvs)(?<!\bDr)(?<!\bNo)(?<!\d)\.(?=\s+[A-Z\u4e00-\u9fff]|$)",
            para,
        )
        for part in parts:
            sent = _clean_text(part)
            if len(sent) >= 12:
                out.append(sent)
    return out or ([_clean_text(normalized)] if len(_clean_text(normalized)) >= 8 else [])


def _normalise_gap_type(raw: Any) -> str:
    val = _clean_text(raw).lower().replace("-", "_").replace(" ", "_")
    if val in VALID_GAP_TYPES:
        return val
    if any(k in val for k in ("contra", "conflict", "discrep", "inconsist")):
        return "contradiction"
    if any(k in val for k in ("scale", "domain", "generaliz", "transfer", "stabil")):
        return "scale_or_domain"
    if any(k in val for k in ("method", "protocol", "characteriz", "metric", "benchmark")):
        return "methodology"
    return "limitation"


def _build_verified_anchor(
    project_id: str,
    paper_id: str,
    papers_by_id: dict[str, dict[str, Any]],
    *,
    value: str = "",
    exact_quote: str = "",
) -> dict[str, Any]:
    pid = str(paper_id or "").strip()
    paper = papers_by_id.get(pid)
    if paper is None and pid:
        paper = storage.get_project_paper(project_id, pid)
    paper = paper or {}
    verified = lit_library.verify_cell_provenance(
        project_id,
        pid,
        {"value": _clean_text(value), "exact_quote": _clean_text(exact_quote)},
    )
    return {
        "paper_id": pid,
        "title": str(paper.get("title") or ""),
        "year": paper.get("year"),
        "doi": str(paper.get("doi") or ""),
        "value": str(verified.get("value") or ""),
        "exact_quote": str(verified.get("exact_quote") or ""),
        "page_number": verified.get("page_number"),
        "quote_verified": bool(verified.get("quote_verified")),
        "match_score": float(verified.get("match_score") or 0.0),
        "source_scope": str(verified.get("source_scope") or "unverified"),
    }


def _collect_matrix_limitations(
    project_id: str,
    papers_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    matrices = storage.list_literature_matrices(project_id, limit=10)
    target_matrix = next(
        (m for m in matrices if isinstance(m.get("rows"), list) and m.get("rows")),
        None,
    )
    if not target_matrix:
        return []
    entries: list[dict[str, Any]] = []
    for row in target_matrix.get("rows") or []:
        if not isinstance(row, dict):
            continue
        paper_id = str(row.get("paper_id") or "").strip()
        if paper_id not in papers_by_id:
            continue
        cells = row.get("cells")
        if not isinstance(cells, dict):
            continue
        for col_name, cell in cells.items():
            if not _LIMITATION_COLUMN_RE.search(str(col_name or "")):
                continue
            if not isinstance(cell, dict):
                continue
            quote = _clean_text(cell.get("exact_quote"))
            value = _clean_text(cell.get("value"))
            if not quote:
                continue
            anchor = _build_verified_anchor(
                project_id,
                paper_id,
                papers_by_id,
                value=value or quote,
                exact_quote=quote,
            )
            if anchor["quote_verified"]:
                entries.append(
                    {
                        "source": "matrix",
                        "column": str(col_name),
                        "paper_id": paper_id,
                        "value": value,
                        "anchor": anchor,
                    }
                )
    return entries


def _collect_chunk_limitations(
    project_id: str,
    papers: list[dict[str, Any]],
    papers_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    for paper in papers:
        paper_id = paper["id"]
        for chunk in storage.list_paper_chunks(project_id, paper_id):
            chunk_text = str(chunk.get("text") or "")
            if not _LIMITATION_SENTENCE_RE.search(chunk_text):
                continue
            for sent in _split_sentences(chunk_text):
                if not _LIMITATION_SENTENCE_RE.search(sent):
                    continue
                norm_key = (paper_id, re.sub(r"\W+", "", sent.casefold())[:160])
                if norm_key in seen_keys:
                    continue
                seen_keys.add(norm_key)
                anchor = _build_verified_anchor(
                    project_id,
                    paper_id,
                    papers_by_id,
                    value=sent[:240],
                    exact_quote=sent[:360],
                )
                if anchor["quote_verified"]:
                    entries.append(
                        {
                            "source": "chunk",
                            "column": str(chunk.get("section") or ""),
                            "paper_id": paper_id,
                            "value": sent[:240],
                            "anchor": anchor,
                        }
                    )
    return entries


def _topic_relevance(text: str, topic: str) -> float:
    if not topic.strip():
        return 0.0
    topic_tokens = set(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", topic.casefold()))
    if not topic_tokens:
        return 0.0
    body_tokens = set(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", text.casefold()))
    return len(topic_tokens & body_tokens) / max(1, len(topic_tokens))


def _deterministic_limitation_gaps(
    project_id: str,
    papers: list[dict[str, Any]],
    papers_by_id: dict[str, dict[str, Any]],
    *,
    topic: str,
    max_gaps: int,
) -> list[dict[str, Any]]:
    matrix_items = _collect_matrix_limitations(project_id, papers_by_id)
    chunk_items = _collect_chunk_limitations(project_id, papers, papers_by_id)

    combined: list[dict[str, Any]] = []
    seen_quotes: set[tuple[str, str]] = set()
    for item in [*matrix_items, *chunk_items]:
        anchor = item["anchor"]
        key = (anchor["paper_id"], re.sub(r"\W+", "", anchor["exact_quote"].casefold())[:160])
        if key in seen_quotes:
            continue
        seen_quotes.add(key)
        combined.append(item)

    if topic.strip():
        combined.sort(
            key=lambda it: (
                1 if it["source"] == "matrix" else 0,
                _topic_relevance(
                    f"{it['anchor'].get('title', '')} {it['anchor'].get('exact_quote', '')}",
                    topic,
                ),
                1 if it["anchor"].get("source_scope") == "fulltext" else 0,
            ),
            reverse=True,
        )
    else:
        combined.sort(
            key=lambda it: (
                1 if it["source"] == "matrix" else 0,
                1 if it["anchor"].get("source_scope") == "fulltext" else 0,
                float(it["anchor"].get("match_score") or 0.0),
            ),
            reverse=True,
        )

    gaps: list[dict[str, Any]] = []
    for idx, item in enumerate(combined[:max_gaps], 1):
        anchor = item["anchor"]
        paper_title = anchor.get("title") or "未命名文献"
        page_label = f"p.{anchor['page_number']}" if anchor.get("page_number") else "摘要"
        source_tag = "对比矩阵已核验局限性" if item["source"] == "matrix" else f"原文局限性摘录（{page_label}）"
        quote_text = anchor["exact_quote"]
        val_text = _clean_text(item.get("value"))
        if item["source"] == "matrix" and val_text and val_text.casefold() != quote_text.casefold():
            desc = f"{val_text}（原文摘录：{quote_text}）"
        else:
            desc = quote_text
        gaps.append(
            {
                "id": f"gap_excerpt_{idx}",
                "title": f"{source_tag}：{paper_title[:68]}",
                "gap_type": "limitation",
                "description": desc,
                "evidence_anchors": [anchor],
                "suggested_angle": "",
            }
        )
    return gaps


def _anchor_verification_summary(gaps: list[dict[str, Any]]) -> dict[str, int]:
    total = verified = fulltext = abstract = 0
    for gap in gaps:
        for anchor in gap.get("evidence_anchors") or []:
            total += 1
            if anchor.get("quote_verified"):
                verified += 1
                scope = anchor.get("source_scope")
                if scope == "fulltext":
                    fulltext += 1
                elif scope == "abstract":
                    abstract += 1
    return {
        "total": total,
        "verified": verified,
        "unverified": total - verified,
        "fulltext": fulltext,
        "abstract": abstract,
    }


async def extract_research_gaps(
    project_id: str,
    *,
    topic: str = "",
    paper_ids: list[str] | None = None,
    max_gaps: int = 6,
    llm_fn: Callable[[str], Any] | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Extract evidence-anchored research gaps grounded strictly in the project literature library."""
    cap = max(1, min(12, int(max_gaps or 6)))
    topic_clean = _clean_text(topic)

    selected = [storage.get_project_paper(project_id, pid) for pid in (paper_ids or [])]
    papers = [paper for paper in selected if paper]
    if not papers:
        papers = storage.list_project_papers(project_id, limit=200)

    if not papers:
        return {
            "ok": False,
            "requires_library": True,
            "requires_model": False,
            "mode": "empty_library",
            "warning": EMPTY_LIBRARY_WARNING,
            "gaps": [],
        }

    papers_by_id = {paper["id"]: paper for paper in papers}
    matrix_limitations = _collect_matrix_limitations(project_id, papers_by_id)

    active_llm = llm_fn
    if active_llm is None and use_llm and _has_configured_model():
        active_llm = lambda prompt: _configured_llm(
            project_id,
            prompt,
            "你是严谨的科研文献空白提炼专家。只能基于提供的原文分块与已核验矩阵单元格提炼研究空白，严禁编造任何原句或结论。",
        )

    raw_response = ""
    if active_llm is not None:
        paper_context_blocks: list[str] = []
        for paper in papers[:24]:
            chunks = storage.list_paper_chunks(project_id, paper["id"])
            # Prioritize limitation-bearing chunks and spread across pages within prompt budget
            lim_chunks = [c for c in chunks if _LIMITATION_SENTENCE_RE.search(str(c.get("text") or ""))]
            other_chunks = [c for c in chunks if c not in lim_chunks]
            selected_chunks = (lim_chunks + other_chunks)[:10]
            chunk_payload = [
                {
                    "page_number": c.get("page_number"),
                    "section": c.get("section") or "",
                    "source_scope": c.get("source_scope") or "fulltext",
                    "text": str(c.get("text") or "")[:900],
                }
                for c in selected_chunks
            ]
            paper_context_blocks.append(
                json.dumps(
                    {
                        "paper_id": paper["id"],
                        "title": paper.get("title") or "",
                        "year": paper.get("year"),
                        "doi": paper.get("doi") or "",
                        "chunks": chunk_payload,
                    },
                    ensure_ascii=False,
                )
            )
        matrix_payload = [
            {
                "paper_id": item["paper_id"],
                "column": item["column"],
                "value": item["value"],
                "exact_quote": item["anchor"]["exact_quote"],
                "page_number": item["anchor"]["page_number"],
            }
            for item in matrix_limitations[:20]
        ]
        prompt = "\n".join(
            [
                "请基于以下项目文献库的原文分块与已核验对比矩阵局限性，提炼至多 "
                f"{cap} 条高价值、可证伪的研究空白（Research Gaps）。",
                f"聚焦主题：{topic_clean}" if topic_clean else "聚焦主题：当前项目文献库整体研究脉络",
                "规则：",
                "1. 每条研究空白必须从论文局限性、方法矛盾、表征缺口或泛化/稳定性瓶颈出发；",
                "2. gap_type 只能取 limitation / contradiction / scale_or_domain / methodology；",
                "3. evidence_anchors 中的 exact_quote 必须是给定原文分块中的逐字原句，严禁改写或凭空捏造；",
                "4. 仅返回合法 JSON：{\"gaps\": [{\"id\": \"gap_1\", \"title\": \"...\", \"gap_type\": \"limitation\", "
                "\"description\": \"...\", \"evidence_anchors\": [{\"paper_id\": \"...\", \"value\": \"...\", "
                "\"exact_quote\": \"...\"}], \"suggested_angle\": \"...\"}]}。",
                "已核验矩阵局限性：" + json.dumps(matrix_payload, ensure_ascii=False),
                "文献原文分块：",
                *paper_context_blocks,
            ]
        )
        try:
            raw_response = await _invoke_llm(active_llm, prompt)
        except Exception:
            raw_response = ""

    if not raw_response:
        fallback_gaps = _deterministic_limitation_gaps(
            project_id,
            papers,
            papers_by_id,
            topic=topic_clean,
            max_gaps=cap,
        )
        warning = (
            ""
            if fallback_gaps
            else "文献库中暂未匹配到显式局限性原句；配置可用大模型后可进行深度跨文献空白综合。"
        )
        return {
            "ok": True,
            "project_id": project_id,
            "topic": topic_clean,
            "requires_library": False,
            "requires_model": True,
            "model_error": GAP_MODEL_REQUIRED_MSG,
            "mode": "matrix_limitations_only",
            "warning": warning,
            "paper_count": len(papers),
            "verification_summary": _anchor_verification_summary(fallback_gaps),
            "gaps": fallback_gaps,
        }

    parsed = _parse_json_response(raw_response, {})
    raw_gaps = (
        parsed.get("gaps", [])
        if isinstance(parsed, dict)
        else parsed
        if isinstance(parsed, list)
        else []
    )
    if not isinstance(raw_gaps, list) or not raw_gaps:
        fallback_gaps = _deterministic_limitation_gaps(
            project_id,
            papers,
            papers_by_id,
            topic=topic_clean,
            max_gaps=cap,
        )
        return {
            "ok": True,
            "project_id": project_id,
            "topic": topic_clean,
            "requires_library": False,
            "requires_model": False,
            "model_error": "",
            "mode": "matrix_limitations_only",
            "warning": "模型未返回可解析的研究空白 JSON，已降级展示文献库已核验的局限性原文摘录。",
            "paper_count": len(papers),
            "verification_summary": _anchor_verification_summary(fallback_gaps),
            "gaps": fallback_gaps,
        }

    verified_gaps: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_gaps[:cap], 1):
        if not isinstance(item, dict):
            continue
        raw_anchors = item.get("evidence_anchors") or item.get("anchors") or []
        if isinstance(raw_anchors, dict):
            raw_anchors = [raw_anchors]
        anchors: list[dict[str, Any]] = []
        for raw_anchor in raw_anchors if isinstance(raw_anchors, list) else []:
            if not isinstance(raw_anchor, dict):
                continue
            pid = str(raw_anchor.get("paper_id") or raw_anchor.get("id") or "").strip()
            quote = _clean_text(raw_anchor.get("exact_quote") or raw_anchor.get("quote"))
            val = _clean_text(raw_anchor.get("value") or raw_anchor.get("claim") or quote)
            anchors.append(
                _build_verified_anchor(
                    project_id,
                    pid,
                    papers_by_id,
                    value=val,
                    exact_quote=quote,
                )
            )
        gap_id = _clean_text(item.get("id")) or f"gap_{idx}_{uuid.uuid4().hex[:6]}"
        gap_title = _clean_text(item.get("title")) or f"研究空白 #{idx}"
        verified_gaps.append(
            {
                "id": gap_id,
                "title": gap_title,
                "gap_type": _normalise_gap_type(item.get("gap_type")),
                "description": _clean_text(item.get("description")),
                "evidence_anchors": anchors,
                "suggested_angle": _clean_text(item.get("suggested_angle")),
            }
        )

    summary = _anchor_verification_summary(verified_gaps)
    warning = ""
    if summary["unverified"] > 0:
        warning = (
            f"检测到 {summary['unverified']} 条证据锚点未通过原文分块核验，"
            "已自动标记为 quote_verified=False (unverified)，请谨慎采信。"
        )
    return {
        "ok": True,
        "project_id": project_id,
        "topic": topic_clean,
        "requires_library": False,
        "requires_model": False,
        "model_error": "",
        "mode": "llm_verified",
        "warning": warning,
        "paper_count": len(papers),
        "verification_summary": summary,
        "gaps": verified_gaps,
    }


# ---------------------------------------------------------------------------
# FutureHouse Owl-style Precedent Checker
# ---------------------------------------------------------------------------


def _dedupe_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        clean = _clean_text(raw)
        if not clean:
            continue
        key = clean.casefold()
        if key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def _stem_en(word: str) -> str:
    w = word.casefold()
    if len(w) <= 3:
        return w
    for suffix, repl in (
        ("ations", "at"),
        ("ation", "at"),
        ("izing", "iz"),
        ("ising", "is"),
        ("ating", "at"),
        ("ities", "it"),
        ("ility", "il"),
        ("ments", "ment"),
        ("ances", "anc"),
        ("ences", "enc"),
        ("ingly", ""),
        ("ings", ""),
        ("ing", ""),
        ("ies", "y"),
        ("ied", "y"),
        ("eds", ""),
        ("ed", ""),
        ("es", ""),
        ("s", ""),
    ):
        if len(w) > len(suffix) + 3 and w.endswith(suffix):
            return w[: -len(suffix)] + repl
    return w


def _build_queries_from_facets(
    core_system: str,
    method_or_mechanism: str,
    target_task: str,
    keywords: list[str],
    raw_text: str,
) -> list[str]:
    queries: list[str] = []

    def _add_query(parts: list[str]) -> None:
        tokens: list[str] = []
        seen_tok: set[str] = set()
        for part in parts:
            for tok in _clean_text(part).split():
                key = tok.casefold()
                if key not in seen_tok:
                    seen_tok.add(key)
                    tokens.append(tok)
        candidate = " ".join(tokens)[:180].strip()
        if len(candidate) >= 2 and candidate.casefold() not in {q.casefold() for q in queries}:
            queries.append(candidate)

    # Query 1: highest-precision intersection of all three facets
    all_facets = [p for p in (core_system, method_or_mechanism, target_task) if p]
    if all_facets:
        _add_query(all_facets)

    # Query 2: high-recall core_system + method_or_mechanism (best recall across academic APIs)
    if core_system and method_or_mechanism:
        _add_query([core_system, method_or_mechanism])
    if core_system and target_task:
        _add_query([core_system, target_task])
    if method_or_mechanism and target_task:
        _add_query([method_or_mechanism, target_task])

    # Query 3: broader keyword combination for maximum recall
    if keywords:
        _add_query(keywords[:6])
        if len(queries) < 2 and len(keywords) > 2:
            _add_query(keywords[:4])

    # Fallback if text had only unmapped terms
    if not queries:
        fallback = _clean_text(raw_text)[:160]
        if fallback:
            queries.append(fallback)
    if len(queries) == 1 and len(keywords) >= 3:
        _add_query([keywords[0], keywords[-1], *keywords[1:3]])

    return queries[:3]


def decompose_idea_facets(idea_text: str, title: str = "") -> dict[str, Any]:
    """Deterministically decompose a Chinese/English research idea into facets and search queries."""
    combined = _clean_text(f"{title} {idea_text}")
    if not combined:
        return {
            "core_system": "",
            "method_or_mechanism": "",
            "target_task": "",
            "keywords": [],
            "queries_used": [],
        }

    system_terms: list[str] = []
    method_terms: list[str] = []
    task_terms: list[str] = []
    keywords: list[str] = []

    def _bucket_add(term: str, facet: str) -> None:
        if facet == "system":
            system_terms.append(term)
        elif facet == "method":
            method_terms.append(term)
        else:
            task_terms.append(term)
        keywords.append(term)

    # 1. Cross-lingual Chinese scientific glossary matching (longest first)
    remaining_zh = combined
    for zh_term, en_term, facet, _aliases in sorted(
        _ZH_DOMAIN_TERMS, key=lambda item: len(item[0]), reverse=True
    ):
        if zh_term in remaining_zh:
            _bucket_add(en_term, facet)
            remaining_zh = remaining_zh.replace(zh_term, " ")

    # 2. Chemical formulas & hyphenated compounds (e.g., Fe-N-C, CRISPR-Cas13, g-C3N4, ZIF-8)
    for match in _HYPHENATED_TOKEN_RE.finditer(combined):
        tok = match.group(0)
        low = tok.casefold()
        if low in {"single-atom", "single-site", "non-radical", "fenton-like", "solid-state", "lithium-ion", "metal-organic"}:
            continue
        facet = "method" if low in _METHOD_HINTS else "task" if low in _TASK_HINTS else "system"
        _bucket_add(tok, facet)

    # 3. Known multi-word English scientific concepts
    combined_low = combined.casefold()
    for canonical, facet, _weight, aliases in _EN_CONCEPT_CATALOG:
        for alias in aliases:
            if not alias.isascii():
                continue
            pat = rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])"
            if re.search(pat, combined_low):
                display = (
                    "bisphenol A"
                    if canonical == "bisphenol a"
                    else "CO2 reduction"
                    if canonical == "co2 reduction"
                    else "MOF"
                    if canonical == "metal-organic framework"
                    else "Fenton"
                    if canonical == "fenton"
                    else canonical
                )
                _bucket_add(display, facet)
                break

    # 4. Multi-word named entities like "bisphenol A", "vitamin C"
    for match in _MULTIWORD_ENTITY_RE.finditer(combined):
        ent = _clean_text(match.group(0))
        _bucket_add(ent, "task")

    # 5. Remaining high-signal English/chemical tokens
    existing_words = {
        w.casefold()
        for phrase in keywords
        for w in re.findall(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", phrase)
    }
    for match in _EN_WORD_RE.finditer(combined):
        tok = match.group(0)
        low = tok.casefold()
        if low in _EN_STOPWORDS or low in existing_words:
            continue
        # Skip plain numbers or already-captured stems
        if tok.isdigit() or len(tok) < 2:
            continue
        # Skip sub-tokens of hyphenated compounds already extracted
        if any(low in h.casefold().split("-") for h in keywords if "-" in h):
            continue
        if any(_stem_en(low) == _stem_en(w) for w in existing_words if len(w) >= 4):
            continue
        if low in _METHOD_HINTS:
            _bucket_add(tok, "method")
        elif low in _TASK_HINTS:
            _bucket_add(tok, "task")
        elif re.search(r"[A-Z].*\d|\d.*[A-Z]", tok) or (tok.isupper() and 2 <= len(tok) <= 6):
            _bucket_add(tok, "system")
        else:
            # Distribute novel English domain words across empty buckets first
            if len(system_terms) <= len(task_terms):
                _bucket_add(tok, "system")
            else:
                _bucket_add(tok, "task")
        existing_words.add(low)

    # 6. If input is Chinese with few/no English matches, preserve unmapped Chinese phrases
    if not keywords:
        for seg in _ZH_SEGMENT_RE.findall(combined):
            if len(seg) >= 2:
                keywords.append(seg[:20])
                if not system_terms:
                    system_terms.append(seg[:20])
                elif not task_terms:
                    task_terms.append(seg[:20])

    system_terms = _dedupe_preserve(system_terms)
    method_terms = _dedupe_preserve(method_terms)
    task_terms = _dedupe_preserve(task_terms)
    keywords = _dedupe_preserve(keywords)[:14]

    core_system = " ".join(system_terms[:4])
    method_or_mechanism = " ".join(method_terms[:4])
    target_task = " ".join(task_terms[:4])
    queries_used = _build_queries_from_facets(
        core_system,
        method_or_mechanism,
        target_task,
        keywords,
        combined,
    )

    return {
        "core_system": core_system,
        "method_or_mechanism": method_or_mechanism,
        "target_task": target_task,
        "keywords": keywords,
        "queries_used": queries_used,
    }


def _build_scoring_concepts(
    idea_text: str,
    title: str,
    facets: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build weighted bilingual concept units from the idea and decomposed facets."""
    combined = _clean_text(f"{title} {idea_text}")
    combined_low = combined.casefold()
    concepts: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    def _add_concept(label: str, facet: str, weight: float, aliases: tuple[str, ...]) -> None:
        key = label.casefold()
        if not key or key in seen_keys:
            return
        seen_keys.add(key)
        norm_aliases = tuple(dict.fromkeys([label.casefold(), *(a.casefold() for a in aliases if a)]))
        concepts.append(
            {
                "label": label,
                "facet": facet,
                "weight": weight,
                "aliases": norm_aliases,
            }
        )

    # 1. Exact hyphenated chemical formulas / specialized tokens (highest specificity)
    for match in _HYPHENATED_TOKEN_RE.finditer(combined):
        tok = match.group(0)
        low = tok.casefold()
        if low in {"single-atom", "single-site", "non-radical", "fenton-like", "solid-state", "lithium-ion", "metal-organic"}:
            continue
        aliases = [low, low.replace("-", " "), low.replace("-", "")]
        if low == "fe-n-c":
            aliases.extend(["fe-n4", "iron-nitrogen-carbon", "fe single atom", "single-atom fe", "single atom fe", "单原子铁"])
        elif low == "co-n-c":
            aliases.extend(["co-n4", "cobalt-nitrogen-carbon", "co single atom", "single-atom co", "single atom co", "单原子钴"])
        facet = "method" if low in _METHOD_HINTS else "task" if low in _TASK_HINTS else "system"
        _add_concept(tok, facet, 1.65, tuple(aliases))

    # 2. Chinese domain concepts matched in raw idea
    remaining_zh = combined
    for zh_term, en_term, facet, aliases in sorted(
        _ZH_DOMAIN_TERMS, key=lambda item: len(item[0]), reverse=True
    ):
        if zh_term in remaining_zh:
            remaining_zh = remaining_zh.replace(zh_term, " ")
            if zh_term in {"单原子铁催化剂", "单原子铁", "铁单原子"}:
                _add_concept("Fe", "system", 1.35, ("fe", "iron", "fe-n-c", "fe-n4", "铁", "单原子铁"))
                _add_concept("single atom", "system", 1.5, ("single atom", "single-atom", "single-site", "atomically dispersed", "sac", "sacs", "单原子"))
                if "催化剂" in zh_term:
                    _add_concept("catalyst", "system", 0.85, ("catalyst", "catalysts", "catalytic", "catalysis", "催化剂"))
            elif zh_term == "单原子催化剂":
                _add_concept("single atom", "system", 1.5, ("single atom", "single-atom", "single-site", "atomically dispersed", "sac", "sacs", "单原子"))
                _add_concept("catalyst", "system", 0.85, ("catalyst", "catalysts", "catalytic", "catalysis", "催化剂"))
            else:
                weight = 1.45 if facet == "system" else 1.35 if facet == "method" else 1.25
                if en_term in {"catalyst", "activation"}:
                    weight = 0.85
                elif en_term == "degradation":
                    weight = 1.0
                _add_concept(en_term, facet, weight, (zh_term, *aliases))

    # 3. English catalog concepts matched in combined text OR facet strings
    facet_text_low = " ".join(
        [
            combined_low,
            str(facets.get("core_system") or "").casefold(),
            str(facets.get("method_or_mechanism") or "").casefold(),
            str(facets.get("target_task") or "").casefold(),
            " ".join(str(k).casefold() for k in (facets.get("keywords") or [])),
        ]
    )
    for canonical, facet, weight, aliases in _EN_CONCEPT_CATALOG:
        if any(
            re.search(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", facet_text_low)
            if alias.isascii()
            else alias in facet_text_low
            for alias in aliases
        ):
            _add_concept(canonical, facet, weight, aliases)

    # 4. Remaining distinctive words from idea_text / title / facets (crucial for orthogonal novel topics)
    covered_aliases = {alias for c in concepts for alias in c["aliases"]}
    covered_stems = {_stem_en(alias) for alias in covered_aliases if alias.isascii() and " " not in alias}
    raw_words = _EN_WORD_RE.findall(combined) + [
        w for kw in (facets.get("keywords") or []) for w in _EN_WORD_RE.findall(str(kw))
    ]
    for tok in raw_words:
        low = tok.casefold()
        if low in _EN_STOPWORDS or len(low) < 3 or tok.isdigit():
            continue
        if low in covered_aliases or _stem_en(low) in covered_stems:
            continue
        # Skip constituent parts of already-added hyphenated concepts
        if any(low in c["label"].casefold().split("-") for c in concepts if "-" in c["label"]):
            continue
        # Skip constituent parts of already-added multi-word concepts
        if any(low in c["label"].casefold().split() for c in concepts if " " in c["label"]):
            continue
        facet = (
            "method"
            if low in _METHOD_HINTS
            else "task"
            if low in _TASK_HINTS
            else "system"
        )
        stem = _stem_en(low)
        aliases = (low, stem) if len(stem) >= 4 else (low,)
        _add_concept(low, facet, 1.25, aliases)
        covered_aliases.add(low)
        covered_stems.add(stem)

    return concepts[:14]


def _concept_matches_text(concept: dict[str, Any], text_low: str, text_stems: set[str]) -> bool:
    if not text_low:
        return False
    for alias in concept["aliases"]:
        if not alias:
            continue
        if not alias.isascii():
            if alias in text_low:
                return True
            continue
        if " " in alias or "-" in alias:
            pattern = re.escape(alias).replace(r"\ ", r"[\s\-]+").replace(r"\-", r"[\s\-]+")
            if re.search(rf"(?<![A-Za-z0-9]){pattern}(?![A-Za-z0-9])", text_low):
                return True
        else:
            if len(alias) <= 3:
                if re.search(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", text_low):
                    return True
            else:
                if re.search(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", text_low):
                    return True
                if _stem_en(alias) in text_stems:
                    return True
    return False


def _score_candidate(
    candidate: dict[str, Any],
    concepts: list[dict[str, Any]],
) -> dict[str, Any]:
    title_text = _clean_text(candidate.get("title"))
    abstract_text = _clean_text(candidate.get("abstract"))
    chunk_text = _clean_text(" ".join(candidate.get("chunk_snippets") or []))
    body_text = _clean_text(f"{title_text} {abstract_text} {chunk_text}")

    title_low = title_text.casefold()
    body_low = body_text.casefold()
    title_stems = {_stem_en(w) for w in _EN_WORD_RE.findall(title_low)}
    body_stems = {_stem_en(w) for w in _EN_WORD_RE.findall(body_low)}

    if not concepts or not body_low:
        return {
            **candidate,
            "overlap_score": 0.0,
            "matched_terms": [],
            "matched_by_facet": {"system": [], "method": [], "task": []},
            "unmatched_terms": [c["label"] for c in concepts],
        }

    total_weight = sum(float(c["weight"]) for c in concepts) or 1.0
    matched_weight = 0.0
    title_matched_weight = 0.0
    matched_terms: list[str] = []
    unmatched_terms: list[str] = []
    matched_by_facet: dict[str, list[str]] = {"system": [], "method": [], "task": []}
    present_facets = {c["facet"] for c in concepts}

    for concept in concepts:
        in_body = _concept_matches_text(concept, body_low, body_stems)
        in_title = _concept_matches_text(concept, title_low, title_stems)
        if in_body or in_title:
            matched_weight += float(concept["weight"])
            matched_terms.append(concept["label"])
            matched_by_facet.setdefault(concept["facet"], []).append(concept["label"])
            if in_title:
                title_matched_weight += float(concept["weight"])
        else:
            unmatched_terms.append(concept["label"])

    concept_ratio = matched_weight / total_weight
    title_ratio = title_matched_weight / total_weight
    hit_facets = sum(1 for f in present_facets if matched_by_facet.get(f))
    facet_ratio = hit_facets / max(1, len(present_facets))

    has_body_beyond_title = bool(abstract_text or chunk_text)
    if has_body_beyond_title:
        raw_score = 0.62 * concept_ratio + 0.23 * title_ratio + 0.15 * facet_ratio
    else:
        raw_score = 0.82 * title_ratio + 0.18 * facet_ratio

    # Prevent single incidental term match from producing an inflated score
    if len(matched_terms) == 1 and len(concepts) >= 3:
        raw_score = min(raw_score, 0.34)
    if len(matched_terms) == 0:
        raw_score = 0.0

    score = round(max(0.0, min(1.0, raw_score)), 4)
    return {
        **candidate,
        "overlap_score": score,
        "matched_terms": matched_terms,
        "matched_by_facet": matched_by_facet,
        "unmatched_terms": unmatched_terms,
    }


def _build_deterministic_comparison(scored: dict[str, Any]) -> dict[str, str]:
    by_facet = scored.get("matched_by_facet") or {}
    sys_hits = by_facet.get("system") or []
    meth_hits = by_facet.get("method") or []
    task_hits = by_facet.get("task") or []
    unmatched = scored.get("unmatched_terms") or []

    system_overlap = (
        f"重合核心体系词：{', '.join(sys_hits)}"
        if sys_hits
        else "未检测到核心体系关键词直接重合"
    )
    method_parts = []
    if meth_hits:
        method_parts.append(f"重合方法/机理词：{', '.join(meth_hits)}")
    if task_hits:
        method_parts.append(f"重合任务/对象词：{', '.join(task_hits)}")
    method_overlap = "；".join(method_parts) if method_parts else "未检测到方法/机理关键词直接重合"

    if unmatched:
        key_difference = f"当前想法中未在该先驱命中的要素：{', '.join(unmatched[:6])}"
    else:
        key_difference = (
            "该先驱已覆盖当前想法的全部主要核心词，需深入核对实验条件、定量指标与机理解释以确认真实差异。"
        )
    return {
        "system_overlap": system_overlap,
        "method_overlap": method_overlap,
        "key_difference": key_difference,
    }


def _merge_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    by_doi: dict[str, dict[str, Any]] = {}
    by_title: dict[str, dict[str, Any]] = {}

    for item in candidates:
        title = _clean_text(item.get("title"))
        if not title:
            continue
        doi = _normalize_doi(item.get("doi"))
        tkey = _title_key(title)
        existing = (by_doi.get(doi) if doi else None) or (by_title.get(tkey) if tkey else None)
        if existing is not None:
            # Prefer project library identity if either copy is from library
            if item.get("source_origin") == "library" and existing.get("source_origin") != "library":
                existing["source_origin"] = "library"
                existing["paper_id"] = item["paper_id"]
                if item.get("page_number") is not None:
                    existing["page_number"] = item.get("page_number")
                if item.get("exact_quote"):
                    existing["exact_quote"] = item.get("exact_quote")
            if doi and not existing.get("doi"):
                existing["doi"] = doi
                by_doi[doi] = existing
            if not existing.get("url") and item.get("url"):
                existing["url"] = item["url"]
            if not existing.get("venue") and item.get("venue"):
                existing["venue"] = item["venue"]
            if existing.get("year") is None and item.get("year") is not None:
                existing["year"] = item["year"]
            if len(item.get("authors") or []) > len(existing.get("authors") or []):
                existing["authors"] = list(item["authors"])
            if len(str(item.get("abstract") or "")) > len(str(existing.get("abstract") or "")):
                existing["abstract"] = item["abstract"]
            existing["chunk_snippets"] = _dedupe_preserve(
                list(existing.get("chunk_snippets") or []) + list(item.get("chunk_snippets") or [])
            )[:4]
            existing["sources"] = _dedupe_preserve(
                list(existing.get("sources") or []) + list(item.get("sources") or [])
            )
        else:
            record = {
                "paper_id": str(item.get("paper_id") or uuid.uuid4().hex[:12]),
                "title": title,
                "authors": [_clean_text(a) for a in (item.get("authors") or []) if _clean_text(a)][:10],
                "year": int(item["year"]) if item.get("year") not in (None, "") else None,
                "venue": _clean_text(item.get("venue")),
                "doi": doi,
                "url": _clean_text(item.get("url"))
                or (f"https://doi.org/{quote(doi, safe='/')}" if doi else ""),
                "source_origin": "library" if item.get("source_origin") == "library" else "external",
                "sources": _dedupe_preserve(list(item.get("sources") or [])),
                "abstract": _clean_text(item.get("abstract")),
                "chunk_snippets": _dedupe_preserve(list(item.get("chunk_snippets") or []))[:4],
                "page_number": item.get("page_number"),
                "exact_quote": _clean_text(item.get("exact_quote")),
            }
            merged.append(record)
            if doi:
                by_doi[doi] = record
            if tkey:
                by_title[tkey] = record
    return merged


def _enforce_novelty_floor(
    proposed_verdict: str,
    top_score: float,
    top_term_count: int,
    *,
    has_candidates: bool,
    local_only: bool,
    all_external_failed: bool,
) -> tuple[str, bool]:
    """Enforce mandatory anti-collision floor; returns (final_verdict, was_overridden)."""
    proposed = proposed_verdict if proposed_verdict in VERDICT_LABELS else ""
    if top_score >= 0.78 and top_term_count >= 3:
        return "likely_duplicate", bool(proposed and proposed != "likely_duplicate")
    if top_score >= 0.68 and top_term_count >= 3:
        final = "likely_duplicate" if proposed == "likely_duplicate" else "partial_overlap"
        return final, bool(proposed == "high_novelty")
    if not has_candidates:
        return "insufficient_evidence", bool(proposed and proposed != "insufficient_evidence")
    if local_only:
        if top_score >= 0.45 and top_term_count >= 2:
            final = proposed if proposed in {"partial_overlap", "likely_duplicate"} else "partial_overlap"
            return final, bool(proposed == "high_novelty")
        return "insufficient_evidence", bool(proposed and proposed != "insufficient_evidence")
    if all_external_failed and top_score < 0.45:
        return "insufficient_evidence", bool(proposed and proposed != "insufficient_evidence")
    if proposed:
        return proposed, False
    if top_score >= 0.45 and top_term_count >= 2:
        return "partial_overlap", False
    return "high_novelty", False


def _default_summary_and_advice(
    verdict: str,
    precedents: list[dict[str, Any]],
    *,
    local_only: bool,
    all_external_failed: bool,
) -> tuple[str, str]:
    top = precedents[0] if precedents else None
    if verdict == "likely_duplicate" and top:
        summary = (
            f"检测到高重合先驱文献《{top['title']}》（重合度 {top['overlap_score']:.2f}，"
            f"命中核心词：{', '.join(top['matched_terms'][:6])}），当前思路存在明显撞车风险。"
        )
        advice = (
            "建议不要直接重复现有体系与任务组合，应转向更明确的差异化突破点："
            "例如更换关键活性中心/调控机理、引入原位表征验证新机制、或在极端工况/跨尺度泛化上给出定量超越证据。"
        )
    elif verdict == "partial_overlap" and top:
        summary = (
            f"检索到部分重合先驱文献《{top['title']}》（最高重合度 {top['overlap_score']:.2f}，"
            f"重合词：{', '.join(top['matched_terms'][:5])}），需清晰界定与已有工作的创新边界。"
        )
        advice = (
            "建议在立项与实验设计中将上述最相近先驱设为强制基线（Baseline），"
            "针对未重合要素设计对照消融实验，量化说明新方案在性能、机理或适用域上的净增益。"
        )
    elif verdict == "high_novelty":
        top_desc = (
            f"最相近文献《{top['title']}》重合度仅 {top['overlap_score']:.2f}"
            if top
            else "未发现高重合直接先驱"
        )
        summary = (
            f"在本次多源文献检索范围内，未发现同时覆盖核心体系、方法与目标任务的直接撞车论文（{top_desc}）；"
            "低重合仅表明当前检索范围内未见强近邻，不构成全局首创证明。"
        )
        advice = (
            "建议在启动主实验前先补充同义术语、专利与引文溯源复核，并开展最小可行性验证（MVP）与核心物理/化学假设检验，"
            "排除“无人做是因为路线不可行”的隐性风险。"
        )
    else:
        if local_only:
            summary = "纯本地隐私模式已拦截外网反查新，且项目文献库内未检出高重合先驱，暂无法断言全网新颖性。"
            advice = "可向项目文献库补充导入更多相关 PDF 后再次本地查重，或在脱敏允许前提下临时放开公开关键词外网检索。"
        elif all_external_failed:
            summary = "外部学术检索源全部响应失败，当前缺少足够先驱文献证据做出可靠新颖性判定。"
            advice = "请检查网络连接或稍后重试外部文献反查新，避免在未完成查新前投入实验资源。"
        else:
            summary = "当前检索查询未返回足够的候选先驱文献，证据不足以做出可靠的新颖性结论。"
            advice = "建议补充通用英文学科术语或放宽细分限定词后再次执行反查新，并辅以引文滚雪球追踪。"
    return summary, advice


async def check_precedent(
    project_id: str,
    *,
    idea_text: str,
    title: str = "",
    sources: list[str] | None = None,
    limit: int = 8,
    llm_fn: Callable[[str], Any] | None = None,
    hypothesis_id: str = "",
    executor: Any | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """FutureHouse Owl-style mandatory precedent search and novelty collision check."""
    idea_clean = _clean_text(idea_text)
    title_clean = _clean_text(title)
    if not idea_clean and not title_clean:
        raise ValueError("请输入待反查新的研究想法或假说内容。")
    safe_limit = max(1, min(literature.MAX_LIMIT, int(limit or 8)))

    # 1. Deterministic facet & query decomposition
    det_facets = decompose_idea_facets(idea_clean, title_clean)
    facets: dict[str, Any] = {
        "core_system": det_facets["core_system"],
        "method_or_mechanism": det_facets["method_or_mechanism"],
        "target_task": det_facets["target_task"],
        "keywords": list(det_facets["keywords"]),
    }
    queries_used: list[str] = list(det_facets["queries_used"])

    cfg = load_config()
    is_local_only = cfg.privacy.mode == "local_only"
    warnings: list[str] = []
    errors: dict[str, str] = {}

    active_llm = llm_fn
    if active_llm is None and use_llm and _has_configured_model():
        active_llm = lambda prompt: _configured_llm(
            project_id,
            prompt,
            "你是 FutureHouse Owl 风格的科研查新与先驱比对专家。请客观严格对比先驱论文，严禁粉饰撞车风险。",
        )

    llm_used = False
    if active_llm is not None:
        facet_prompt = "\n".join(
            [
                "请将以下科研想法拆解为结构化要素，并给出 2–3 条高召回英文学术检索查询（仅用公开学术术语，勿包含隐私信息）。",
                f"标题：{title_clean}" if title_clean else "",
                f"想法：{idea_clean}",
                "请只返回 JSON：{\"core_system\": \"...\", \"method_or_mechanism\": \"...\", "
                "\"target_task\": \"...\", \"keywords\": [\"...\"], \"queries\": [\"...\", \"...\"]}。",
            ]
        )
        try:
            raw_facet = await _invoke_llm(active_llm, facet_prompt)
        except Exception:
            raw_facet = ""
        if raw_facet:
            parsed_facet = _parse_json_response(raw_facet, {})
            if isinstance(parsed_facet, dict) and any(
                parsed_facet.get(k) for k in ("core_system", "method_or_mechanism", "target_task", "queries")
            ):
                llm_used = True
                for key in ("core_system", "method_or_mechanism", "target_task"):
                    val = _clean_text(parsed_facet.get(key))
                    if val:
                        facets[key] = val
                llm_kws = parsed_facet.get("keywords")
                if isinstance(llm_kws, list) and llm_kws:
                    facets["keywords"] = _dedupe_preserve(
                        [str(k) for k in llm_kws] + facets["keywords"]
                    )[:16]
                llm_queries = parsed_facet.get("queries") or parsed_facet.get("queries_used")
                if isinstance(llm_queries, list):
                    valid_llm_q = [_clean_text(q)[:180] for q in llm_queries if _clean_text(q)]
                    if valid_llm_q:
                        # Blend LLM queries with primary deterministic query to preserve high recall
                        queries_used = _dedupe_preserve(valid_llm_q[:2] + queries_used[:1])[:3]

    # 2. Always search local project library first
    library_candidates: list[dict[str, Any]] = []
    library_papers = storage.list_project_papers(project_id, limit=500)
    chunk_hits_by_paper: dict[str, list[str]] = {}
    top_chunk_loc_by_paper: dict[str, tuple[int | None, str]] = {}
    for chunk_query in _dedupe_preserve([f"{title_clean} {idea_clean}", *queries_used[:2]]):
        for hit in storage.search_paper_chunks(project_id, chunk_query, limit=25):
            pid = str(hit.get("paper_id") or "")
            if pid:
                snippet_txt = _clean_text(hit.get("text"))[:420]
                chunk_hits_by_paper.setdefault(pid, []).append(snippet_txt)
                if pid not in top_chunk_loc_by_paper and snippet_txt:
                    raw_pg = hit.get("page_number")
                    pg = int(raw_pg) if raw_pg not in (None, "") else None
                    top_chunk_loc_by_paper[pid] = (pg, snippet_txt[:240])

    for paper in library_papers:
        pid = paper["id"]
        doi = _normalize_doi(paper.get("doi"))
        top_pg, top_quote = top_chunk_loc_by_paper.get(pid, (None, ""))
        library_candidates.append(
            {
                "paper_id": pid,
                "title": paper.get("title") or "",
                "authors": paper.get("authors") or [],
                "year": paper.get("year"),
                "venue": paper.get("journal") or "",
                "doi": doi,
                "url": f"https://doi.org/{quote(doi, safe='/')}" if doi else str(paper.get("oa_pdf_url") or ""),
                "source_origin": "library",
                "sources": ["library"],
                "abstract": paper.get("abstract") or "",
                "chunk_snippets": chunk_hits_by_paper.get(pid, []),
                "page_number": top_pg,
                "exact_quote": top_quote,
            }
        )

    # 3. Privacy firewall & external multi-source search
    external_candidates: list[dict[str, Any]] = []
    sources_checked: list[str] = ["library"]
    external_success_count = 0

    if is_local_only:
        warnings.append(LOCAL_ONLY_PRECEDENT_WARNING)
    else:
        requested_sources = (
            [s for s in dict.fromkeys(sources) if s in literature.SOURCES]
            if sources
            else list(DEFAULT_PRECEDENT_SOURCES)
        )
        if not requested_sources:
            requested_sources = list(DEFAULT_PRECEDENT_SOURCES)
        sources_checked.extend(s for s in requested_sources if s not in sources_checked)

        project = storage.get_project(project_id)
        workspace = (
            Path(project["cwd"])
            if project and project.get("cwd")
            else (app_config.WORKSPACES_DIR / "default")
        )
        active_executor = executor or ToolExecutor(workspace)

        for query in queries_used[:2]:
            try:
                res = await literature.search(
                    active_executor,
                    {
                        "query": query,
                        "sources": requested_sources,
                        "limit": safe_limit,
                    },
                )
            except privacy.PrivacyBlockedError:
                is_local_only = True
                sources_checked = ["library"]
                warnings.append(LOCAL_ONLY_PRECEDENT_WARNING)
                break
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {str(exc)[:140]}"
                errors["external"] = err_msg
                warnings.append(f"外部检索异常：{err_msg}")
                continue

            res_counts = res.get("counts") or {}
            if res_counts:
                external_success_count += len(res_counts)
            res_errors = res.get("errors") or {}
            if isinstance(res_errors, dict):
                for src_name, src_err in res_errors.items():
                    errors[str(src_name)] = str(src_err)
                    warnings.append(f"{src_name}: {src_err}")
            for w in res.get("warnings") or []:
                w_clean = _clean_text(w)
                if w_clean:
                    warnings.append(w_clean)

            for idx, paper in enumerate(res.get("papers") or [], 1):
                if not isinstance(paper, dict):
                    continue
                doi = _normalize_doi(paper.get("doi"))
                ext_id = (
                    str(paper.get("openalex_id") or "").strip()
                    or doi
                    or str(paper.get("arxiv_id") or "").strip()
                    or str(paper.get("pmid") or "").strip()
                    or f"ext_{idx}_{uuid.uuid4().hex[:6]}"
                )
                external_candidates.append(
                    {
                        "paper_id": ext_id,
                        "title": paper.get("title") or "",
                        "authors": paper.get("authors") or [],
                        "year": paper.get("year"),
                        "venue": paper.get("venue") or paper.get("journal") or "",
                        "doi": doi,
                        "url": paper.get("url") or (f"https://doi.org/{quote(doi, safe='/')}" if doi else ""),
                        "source_origin": "external",
                        "sources": list(paper.get("sources") or []),
                        "abstract": paper.get("abstract") or "",
                        "chunk_snippets": [],
                    }
                )

    warnings = _dedupe_preserve(warnings)
    all_external_failed = (not is_local_only) and external_success_count == 0 and bool(errors)

    # 4. Merge, score transparently, and pick top 3-5 closest precedents
    merged = _merge_candidates([*library_candidates, *external_candidates])
    concepts = _build_scoring_concepts(idea_clean, title_clean, facets)
    scored = [_score_candidate(cand, concepts) for cand in merged]
    scored.sort(
        key=lambda item: (
            item["overlap_score"],
            len(item["matched_terms"]),
            1 if item["source_origin"] == "library" else 0,
            item["year"] or 0,
        ),
        reverse=True,
    )

    positive_scored = [item for item in scored if item["overlap_score"] > 0.0]
    if len(positive_scored) >= 3:
        selected_scored = positive_scored[:5]
    else:
        selected_scored = scored[:5]

    precedents: list[dict[str, Any]] = []
    for item in selected_scored:
        snippet = item.get("abstract") or (
            item["chunk_snippets"][0] if item.get("chunk_snippets") else ""
        )
        entry: dict[str, Any] = {
            "paper_id": item["paper_id"],
            "title": item["title"],
            "authors": item["authors"],
            "year": item["year"],
            "venue": item["venue"],
            "doi": item["doi"],
            "url": item["url"],
            "source_origin": item["source_origin"],
            "sources": item["sources"],
            "overlap_score": item["overlap_score"],
            "matched_terms": item["matched_terms"],
            "abstract_snippet": _clean_text(snippet)[:420],
            "comparison": _build_deterministic_comparison(item),
        }
        if item.get("page_number") is not None:
            entry["page_number"] = item["page_number"]
        if item.get("exact_quote"):
            entry["exact_quote"] = item["exact_quote"]
        precedents.append(entry)

    top_score = precedents[0]["overlap_score"] if precedents else 0.0
    top_terms = len(precedents[0]["matched_terms"]) if precedents else 0

    # 5. Optional LLM deep per-paper comparison (still bounded by anti-collision hard floor)
    proposed_verdict = ""
    llm_summary = ""
    llm_advice = ""
    if active_llm is not None and precedents:
        compare_prompt = "\n".join(
            [
                "请对以下研究想法与检索到的 Top 先驱论文进行逐维客观对比（严禁将高重合成熟工作粉饰为高新颖性）。",
                f"研究标题：{title_clean}" if title_clean else "",
                f"研究想法：{idea_clean}",
                "拆解要素：" + json.dumps(facets, ensure_ascii=False),
                "候选先驱："
                + json.dumps(
                    [
                        {
                            "paper_id": p["paper_id"],
                            "title": p["title"],
                            "year": p["year"],
                            "venue": p["venue"],
                            "doi": p["doi"],
                            "overlap_score": p["overlap_score"],
                            "matched_terms": p["matched_terms"],
                            "abstract_snippet": p["abstract_snippet"],
                        }
                        for p in precedents
                    ],
                    ensure_ascii=False,
                ),
                "请只返回 JSON：{\"novelty_verdict\": \"high_novelty|partial_overlap|likely_duplicate|insufficient_evidence\", "
                "\"summary\": \"...\", \"differentiation_advice\": \"...\", "
                "\"comparisons\": [{\"paper_id\": \"...\", \"system_overlap\": \"...\", "
                "\"method_overlap\": \"...\", \"key_difference\": \"...\"}]}。",
            ]
        )
        try:
            raw_cmp = await _invoke_llm(active_llm, compare_prompt)
        except Exception:
            raw_cmp = ""
        if raw_cmp:
            parsed_cmp = _parse_json_response(raw_cmp, {})
            if isinstance(parsed_cmp, dict) and any(
                parsed_cmp.get(k) for k in ("novelty_verdict", "summary", "comparisons", "differentiation_advice")
            ):
                llm_used = True
                proposed_verdict = _clean_text(parsed_cmp.get("novelty_verdict")).lower()
                llm_summary = _clean_text(parsed_cmp.get("summary"))
                llm_advice = _clean_text(parsed_cmp.get("differentiation_advice"))
                raw_comparisons = parsed_cmp.get("comparisons") or []
                if isinstance(raw_comparisons, list):
                    cmp_by_id = {
                        str(c.get("paper_id") or "").strip(): c
                        for c in raw_comparisons
                        if isinstance(c, dict) and str(c.get("paper_id") or "").strip()
                    }
                    for idx, prec in enumerate(precedents):
                        override = cmp_by_id.get(prec["paper_id"])
                        if override is None and idx < len(raw_comparisons) and isinstance(raw_comparisons[idx], dict):
                            override = raw_comparisons[idx]
                        if isinstance(override, dict):
                            for field_name in ("system_overlap", "method_overlap", "key_difference"):
                                val = _clean_text(override.get(field_name))
                                if val:
                                    prec["comparison"][field_name] = val

    verdict, overridden = _enforce_novelty_floor(
        proposed_verdict,
        top_score,
        top_terms,
        has_candidates=bool(precedents),
        local_only=is_local_only,
        all_external_failed=all_external_failed,
    )

    default_summary, default_advice = _default_summary_and_advice(
        verdict,
        precedents,
        local_only=is_local_only,
        all_external_failed=all_external_failed,
    )
    if overridden:
        warnings = _dedupe_preserve(
            [
                *warnings,
                f"反撞车硬底线已生效：Top 1 重合度 {top_score:.2f}（命中 {top_terms} 个核心词），判定已修正为「{VERDICT_LABELS[verdict]}」。",
            ]
        )
        summary = default_summary
        differentiation_advice = llm_advice or default_advice
    else:
        summary = llm_summary or default_summary
        differentiation_advice = llm_advice or default_advice

    novelty_caveats = {
        "high_novelty": (
            "低重合仅表示在本次检索范围与关键词覆盖内未见强近邻先驱，不构成全局首创证明；"
            "建议结合同义术语扩展、专利库检索与人工引文追踪进一步核验。"
        ),
        "partial_overlap": (
            "当前重合度仅覆盖本次检索返回的近邻文献，仍需人工核对实验条件、定量指标及未检索子领域。"
        ),
        "likely_duplicate": (
            "已检出高重合先驱文献（正向撞车证据），建议立即核对全文实验细节并重构差异化切入点。"
        ),
        "insufficient_evidence": (
            "当前检索范围受限或返回样本不足，低重合/无命中不构成全局首创证明。"
        ),
    }
    novelty_caveat = novelty_caveats.get(verdict, novelty_caveats["insufficient_evidence"])

    if verdict == "insufficient_evidence":
        confidence = 0.25
    elif verdict == "likely_duplicate":
        # Positive collision evidence (>= 3 matched core concepts and high overlap)
        confidence = round(min(0.96, 0.72 + max(0.0, top_score - 0.78) * 1.0), 2)
    elif verdict == "partial_overlap":
        if llm_used:
            confidence = round(min(0.85, 0.58 + max(0.0, top_score - 0.45) * 0.65), 2)
        else:
            confidence = round(min(0.65, 0.50 + max(0.0, top_score - 0.45) * 0.45), 2)
    else:
        # high_novelty: NEVER monotonically raise novelty confidence as overlap drops;
        # absence of lexical collision in a bounded query does not prove global novelty.
        evidence_breadth = min(len(precedents), 5)
        if llm_used:
            confidence = round(min(0.72, 0.54 + 0.03 * evidence_breadth), 2)
        else:
            confidence = round(min(0.65, 0.45 + 0.03 * evidence_breadth), 2)

    return {
        "ok": True,
        "project_id": project_id,
        "hypothesis_id": str(hypothesis_id or ""),
        "idea_text": idea_clean,
        "title": title_clean,
        "novelty_verdict": verdict,
        "verdict_label": VERDICT_LABELS[verdict],
        "confidence": confidence,
        "novelty_caveat": novelty_caveat,
        "summary": summary,
        "differentiation_advice": differentiation_advice,
        "decomposed_facets": facets,
        "queries_used": queries_used,
        "sources_checked": sources_checked,
        "precedents": precedents,
        "mode": "llm_assisted" if llm_used else "deterministic_retrieval",
        "local_only": is_local_only,
        "warnings": warnings,
        "errors": errors,
    }
