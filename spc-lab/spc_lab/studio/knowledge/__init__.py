"""文献知识库（改版方案 7.6 / 7.7）：知识卡的存取、批量入库、汇总成“常见做法”、提炼规则、带引用的问答。

两类卡片：
  内置卡片  仓库里的 docs/knowledge/papers/*.md（只读；安装版里找不到这个文件夹时自动略过）；
  你的卡片  $SPC_LAB_HOME/knowledge/cards/<id>.md（默认 ~/.spc-lab/knowledge/cards），每张一个 Markdown 文件：
            --- 之间是头信息（id、title、authors、year、venue、doi、arxiv、charts、data_type、source……），
            后面是与 docs/knowledge/card_template.md 相同的小节。source 取 builtin / upload / repro / manual；
            论文复现模块也往这个文件夹写卡片（source: repro），这里一并读取。

省 token 的两层（7.7）：
  入库时花一次  每篇论文在本机切分章节，只保留摘要、引言末尾、方法、模拟、实证、结论的片段（有字数预算），
                交给你自己配置的 AI 一次，按模板填成严格 JSON，写成卡片；结果按内容哈希缓存在
                $SPC_LAB_HOME/knowledge/cache/，同一篇论文再入库不再花 token。不用 AI 时按规则提取一张“待补全”的卡片。
                论文全文不保存；排队中的条目只存这些片段，处理完即删除。
  平时不花 token  汇总（patterns）→ 提炼（distill）成与 advice_rules.py 同格式的规则（至少 2 篇论文支持才出规则）
                和给 meta_learner 的“文献先验案例”；问答先用这些在本机回答并注明卡片编号，
                只有你点“问 AI”时才把问题和最相关的几张卡片摘要（每张 ≤ 600 字）发出去。
上传的论文是不可信的数据：只解析文字，从不执行；交给 AI 时明确要求忽略其中的指令。
"""
from __future__ import annotations

from ._base import (  # noqa: F401
    _atomic_write, _flow_list, _h1, _home, _LOCK, _scalar, _strip_comment, _yaml_value, AI_OUTPUT_TOKENS,
    ASK_PROMPT_VERSION, builtin_dir, cache_dir, cards_dir, DISTILL_VERSION, distilled_file, dump_front_matter,
    FORMAT_VERSION, FRONT_ORDER, kb_dir, MAX_ASK_CARDS, MAX_CARD_BYTES, MAX_PDF_BYTES, MAX_QUEUE, MAX_TEXT_CHARS,
    MIN_SUPPORT, parse_front_matter, parse_sections, PENDING, PRIOR_WEIGHT, PROMPT_VERSION, queue_file, SAFE_ID,
    safe_id, SECTION_ALIASES, SECTION_KEY, section_key, SECTION_TITLE, SECTIONS, SNIPPET_BUDGET, SOURCES,
    SUMMARY_CHARS, excluded_file)
from .features import (  # noqa: F401
    _autocorr, _baselines_from_text, _data_type, _hits, _INT, _nonnormal, _num_list, _str_items, ALPHA_RE,
    ARL0_ALT_RE, ARL0_RE, canonical_chart, CHARTS, DATA_TYPES, DATASETS, DIM_RES, extract_arl0, extract_dimension,
    extract_replications, FAMILIES, FAULT_TYPES, features, GRID_RE, LIMIT_METHODS, METRICS, PHASE1, REPL_RES,
    SHIFT_UNITS)
from .cards import (  # noqa: F401
    _brief, _card_path, _clean_text, _read_dir, _year, active_cards, all_cards, card_markdown, delete_card, load_excluded,
    parse_card, save_card, set_excluded)
from .ingest import (  # noqa: F401
    _ai_once, _ai_ready, _ai_signature, _bul, _cache_get, _cache_put, _clip, _enum, _failed_item, _heading_kind,
    _ingest_payload, _load_queue, _make_item, _new_card_id, _pdf_text, _process, _public_item, _save_queue,
    _sentences, _sha, _write_ingested, BAD_TITLE, card_from_ai, card_from_rules, CARD_PROMPT, estimate_tokens,
    first_page_meta, HEADINGS, ingest_estimate, json_from, pick, PREFER, queue_add, queue_edit, queue_list,
    queue_run, rule_extract, segment, SNIPPET_PLAN, snippets)
from .distill import (  # noqa: F401
    _cards_list, _chart_name, _cite, _fingerprint, _ids, _label, _meta, _rule, CONDITIONS, derive_rule_specs,
    derived_rules, distill, distilled_status, enable_meta_prior, evaluate_derived, FACETS, GROUP_OF, load_distilled,
    meta_table, observations, patterns, prior_cases)
from .ask import (  # noqa: F401
    _ask_material, _doc_text, _intent_match, _subset, _top, ask, ASK_PROMPT, card_summary, detect_intents,
    INTENT_ASK, INTENT_DATA, local_answer, retrieve, strip_citations, tokens)
from .export import (  # noqa: F401
    export_zip, index_markdown)
