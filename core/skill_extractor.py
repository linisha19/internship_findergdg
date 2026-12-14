"""Canonical skill taxonomy, extraction, normalization, and evidence classification."""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Set, Tuple

from database.models import ClassifiedSkill

# Canonical skill -> (category, aliases)
SKILL_CATALOG: Dict[str, Tuple[str, List[str]]] = {
    "Python": ("Programming Language", ["python", "python3", "py"]),
    "Java": ("Programming Language", ["java"]),
    "JavaScript": ("Programming Language", ["javascript", "js", "ecmascript"]),
    "TypeScript": ("Programming Language", ["typescript", "ts"]),
    "C++": ("Programming Language", ["c++", "cpp"]),
    "C": ("Programming Language", ["c language", "ansi c"]),
    "C#": ("Programming Language", ["c#", "csharp"]),
    "Go": ("Programming Language", ["golang", "go language"]),
    "Rust": ("Programming Language", ["rust"]),
    "SQL": ("Programming Language", ["sql", "mysql", "postgresql", "postgres", "sqlite", "tsql", "pl/sql"]),
    "Bash": ("Programming Language", ["bash", "shell scripting", "zsh", "shell"]),
    "R": ("Programming Language", ["r programming", "rstudio"]),
    "FastAPI": ("Framework", ["fastapi"]),
    "Flask": ("Framework", ["flask"]),
    "Django": ("Framework", ["django"]),
    "Streamlit": ("Framework", ["streamlit"]),
    "React": ("Framework", ["react", "reactjs", "react.js"]),
    "Next.js": ("Framework", ["nextjs", "next.js"]),
    "Node.js": ("Framework", ["nodejs", "node.js", "express.js", "expressjs"]),
    "Spring Boot": ("Framework", ["spring boot", "springboot"]),
    "PyTorch": ("Framework", ["pytorch", "torch"]),
    "TensorFlow": ("Framework", ["tensorflow", "tf", "keras"]),
    "Scikit-learn": ("Framework", ["scikit-learn", "sklearn", "scikit learn"]),
    "Pandas": ("Framework", ["pandas"]),
    "NumPy": ("Framework", ["numpy"]),
    "LangChain": ("Framework", ["langchain", "langgraph"]),
    "Hugging Face": ("Framework", ["hugging face", "huggingface", "transformers"]),
    "Docker": ("Tool", ["docker", "containers"]),
    "Kubernetes": ("Tool", ["kubernetes", "k8s"]),
    "Git": ("Tool", ["git", "github", "gitlab"]),
    "Linux": ("Tool", ["linux", "ubuntu", "kali linux", "debian"]),
    "AWS": ("Tool", ["aws", "amazon web services", "ec2", "s3", "lambda"]),
    "GCP": ("Tool", ["gcp", "google cloud", "google cloud platform"]),
    "Azure": ("Tool", ["azure", "microsoft azure"]),
    "Terraform": ("Tool", ["terraform", "iac"]),
    "CI/CD": ("Tool", ["ci/cd", "github actions", "jenkins", "gitlab ci"]),
    "PostgreSQL": ("Tool", ["postgresql", "postgres"]),
    "MongoDB": ("Tool", ["mongodb", "mongo"]),
    "Redis": ("Tool", ["redis"]),
    "Spark": ("Tool", ["apache spark", "pyspark", "spark"]),
    "Kafka": ("Tool", ["kafka", "apache kafka"]),
    "Airflow": ("Tool", ["airflow", "apache airflow"]),
    "Tableau": ("Tool", ["tableau"]),
    "Power BI": ("Tool", ["power bi", "powerbi"]),
    "Wireshark": ("Tool", ["wireshark"]),
    "Burp Suite": ("Tool", ["burp suite", "burpsuite"]),
    "Nmap": ("Tool", ["nmap"]),
    "Metasploit": ("Tool", ["metasploit"]),
    "SIEM": ("Tool", ["siem", "splunk", "qradar", "wazuh", "elk", "sentinel"]),
    "Maltego": ("Tool", ["maltego"]),
    "Shodan": ("Tool", ["shodan"]),
    "Machine Learning": ("Domain", ["machine learning", "ml", "supervised learning", "deep learning"]),
    "Natural Language Processing": ("Domain", ["nlp", "natural language processing", "llm", "llms", "rag"]),
    "Computer Vision": ("Domain", ["computer vision", "opencv", "yolo"]),
    "Data Science": ("Domain", ["data science", "data analysis", "exploratory data analysis", "statistics"]),
    "Cybersecurity": ("Domain", ["cybersecurity", "information security", "infosec", "appsec", "soc"]),
    "Threat Intelligence": ("Domain", ["threat intelligence", "cti", "mitre att&ck", "iocs"]),
    "OSINT": ("Domain", ["osint", "open source intelligence", "open-source intelligence"]),
    "Penetration Testing": ("Domain", ["penetration testing", "pentesting", "vulnerability assessment", "owasp"]),
    "Network Security": ("Domain", ["network security", "firewalls", "ids/ips", "tcp/ip"]),
    "Cloud Computing": ("Domain", ["cloud computing", "cloud architecture", "serverless"]),
    "REST APIs": ("Technical Skill", ["rest api", "rest apis", "restful", "api development", "graphql"]),
    "Microservices": ("Technical Skill", ["microservices", "distributed systems"]),
    "System Design": ("Technical Skill", ["system design", "software architecture"]),
    "Data Structures & Algorithms": ("Technical Skill", ["dsa", "data structures", "algorithms"]),
    "Prompt Engineering": ("Technical Skill", ["prompt engineering", "ai agents"]),
    "Product Analytics": ("Technical Skill", ["product analytics", "a/b testing", "mixpanel"]),
    "Financial Modeling": ("Technical Skill", ["financial modeling", "quantitative analysis", "quant"]),
}

_ALIAS_MAP: Dict[str, str] = {}
for _canonical, (_cat, _aliases) in SKILL_CATALOG.items():
    _ALIAS_MAP[_canonical.lower()] = _canonical
    for _al in _aliases:
        _ALIAS_MAP[_al.lower()] = _canonical


def canonicalize_skill(raw_skill: str) -> str:
    """Normalize a raw skill label to its canonical spelling when recognized."""
    cleaned = re.sub(r"\s+", " ", (raw_skill or "")).strip()
    if not cleaned:
        return ""
    return _ALIAS_MAP.get(cleaned.lower(), cleaned)


def get_skill_category(skill: str) -> str:
    canonical = canonicalize_skill(skill)
    if canonical in SKILL_CATALOG:
        return SKILL_CATALOG[canonical][0]
    return "Technical Skill"


def deduplicate_skills(skills: Iterable[str]) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for raw in skills:
        canon = canonicalize_skill(str(raw or ""))
        if not canon:
            continue
        key = canon.lower()
        if key not in seen:
            seen.add(key)
            out.append(canon)
    return out


def extract_skills_from_text(text: str) -> List[str]:
    """Deterministically extract recognized technical skills from free text using boundary matching."""
    if not text:
        return []
    lowered = text.lower()
    found: List[str] = []
    seen: Set[str] = set()

    for canonical, (_, aliases) in SKILL_CATALOG.items():
        candidates = [canonical.lower(), *aliases]
        for cand in candidates:
            # Short tokens (like C, R, Go, ML, TF) require strict word boundaries and avoid noise.
            if cand in {"c", "r", "go", "py", "ts", "js", "tf", "ml"}:
                if cand == "c":
                    matched = bool(re.search(r"(?<![a-z0-9+#])c(?![a-z0-9+#])", text))
                elif cand == "r":
                    matched = bool(re.search(r"(?<![a-zA-Z0-9])R(?![a-zA-Z0-9])", text))
                elif cand == "go":
                    matched = bool(re.search(r"\b(?:golang|Go)\b", text))
                else:
                    matched = bool(re.search(rf"(?<![a-z0-9]){re.escape(cand)}(?![a-z0-9])", lowered))
            else:
                escaped = re.escape(cand)
                matched = bool(re.search(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])", lowered))
            if matched:
                key = canonical.lower()
                if key not in seen:
                    seen.add(key)
                    found.append(canonical)
                break
    return found


def classify_skills_against_evidence(
    *,
    skills: Iterable[str],
    projects_text: str = "",
    experience_text: str = "",
    coursework_text: str = "",
    full_resume_text: str = "",
) -> List[ClassifiedSkill]:
    """Classify skills into demonstrated / partially_demonstrated / listed_without_evidence / not_found."""
    all_skills = deduplicate_skills(skills)
    evidence_blobs = {
        "project": [line.strip() for line in re.split(r"[\n•\-]+", projects_text) if line.strip()],
        "experience": [line.strip() for line in re.split(r"[\n•\-]+", experience_text) if line.strip()],
        "coursework": [line.strip() for line in re.split(r"[\n•\-]+", coursework_text) if line.strip()],
    }

    classified: List[ClassifiedSkill] = []
    full_lower = (full_resume_text or "").lower()

    for sk in all_skills:
        canon = canonicalize_skill(sk)
        cat = get_skill_category(canon)
        aliases = [canon.lower()]
        if canon in SKILL_CATALOG:
            aliases.extend(a.lower() for a in SKILL_CATALOG[canon][1])

        def _find_matches(lines: List[str]) -> List[str]:
            hits: List[str] = []
            for ln in lines:
                ln_low = ln.lower()
                if any(re.search(rf"(?<![a-z0-9]){re.escape(al)}(?![a-z0-9])", ln_low) for al in aliases if len(al) > 1):
                    hits.append(ln[:180])
                elif len(canon) == 1 and re.search(rf"(?<![a-zA-Z0-9]){re.escape(canon)}(?![a-zA-Z0-9])", ln):
                    hits.append(ln[:180])
            return hits[:3]

        exp_hits = _find_matches(evidence_blobs["experience"])
        proj_hits = _find_matches(evidence_blobs["project"])
        course_hits = _find_matches(evidence_blobs["coursework"])

        if exp_hits or proj_hits:
            ev = (exp_hits + proj_hits)[:3]
            classified.append(
                ClassifiedSkill(
                    skill=canon,
                    category=cat,
                    evidence_status="demonstrated",
                    supporting_evidence=ev,
                    confidence=0.9 if (exp_hits and proj_hits) else 0.82,
                )
            )
        elif course_hits:
            classified.append(
                ClassifiedSkill(
                    skill=canon,
                    category=cat,
                    evidence_status="partially_demonstrated",
                    supporting_evidence=course_hits,
                    confidence=0.65,
                )
            )
        elif any(re.search(rf"(?<![a-z0-9]){re.escape(al)}(?![a-z0-9])", full_lower) for al in aliases if len(al) > 1):
            classified.append(
                ClassifiedSkill(
                    skill=canon,
                    category=cat,
                    evidence_status="listed_without_evidence",
                    supporting_evidence=["Listed in resume skills section without project/experience proof"],
                    confidence=0.5,
                )
            )
        else:
            classified.append(
                ClassifiedSkill(
                    skill=canon,
                    category=cat,
                    evidence_status="not_found",
                    supporting_evidence=[],
                    confidence=0.4,
                )
            )
    return classified
