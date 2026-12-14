"""Personalised learning roadmap & portfolio project generator."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.llm_client import LearningRoadmapSchema, LLMClient
from core.profile_parser import summarize_profile_for_llm
from database.models import StudentProfile
from utils.date_utils import utc_now_iso

_RESOURCE_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "Python": {
        "resources": ["Official Python Docs (docs.python.org/3/tutorial)", "Real Python OOP & Async Guides"],
        "exercises": ["Build a typed CLI data pipeline with pytest unit tests", "Implement rate-limited API client with retries"],
        "project": "Automated Web Data Collector & Analytics CLI with SQLite persistence and pytest suite",
        "duration": "Estimate: 2-3 weeks",
    },
    "Docker": {
        "resources": ["Docker Official Get Started Guide", "Play with Docker interactive labs"],
        "exercises": ["Write a multi-stage Dockerfile for a FastAPI or Streamlit app", "Compose app + Postgres/Redis services locally"],
        "project": "Containerised Internship Microservice Stack with Docker Compose and health checks",
        "duration": "Estimate: 1-2 weeks",
    },
    "Kubernetes": {
        "resources": ["Kubernetes Official Tutorials (minikube / kind)", "CNCF Kubernetes Basics"],
        "exercises": ["Deploy a stateless web service with readiness/liveness probes", "Configure ConfigMaps, Secrets, and horizontal autoscaling"],
        "project": "Multi-container FastAPI deployment on local kind/minikube cluster with automated rollout scripts",
        "duration": "Estimate: 2-4 weeks",
    },
    "SIEM": {
        "resources": ["Wazuh Open-Source SIEM Documentation", "Elastic Security SIEM Quickstart & Detection Rules"],
        "exercises": ["Ingest Linux auth and web server logs into a local SIEM", "Write 5 Sigma/correlation rules for brute-force and recon alerts"],
        "project": "Home SOC Telemetry Lab: Log ingestion, custom Sigma alert rules, and automated incident triage playbook",
        "duration": "Estimate: 2-3 weeks",
    },
    "Threat Intelligence": {
        "resources": ["MITRE ATT&CK Matrix & Getting Started", "MISP Threat Sharing & OpenCTI Documentation"],
        "exercises": ["Map a public malware advisory to MITRE ATT&CK TTPs", "Build an IOC enrichment script querying public abuse feeds"],
        "project": "Automated Threat Intelligence Aggregator mapping IOCs to MITRE ATT&CK techniques in a dashboard",
        "duration": "Estimate: 2-3 weeks",
    },
    "PyTorch": {
        "resources": ["PyTorch Official 60-Minute Blitz", "Hugging Face Deep Learning / Fine-tuning Course"],
        "exercises": ["Train a custom Dataset/DataLoader classifier with validation metrics", "Export and benchmark ONNX or TorchScript inference"],
        "project": "Domain-specific NLP/Vision classifier trained in PyTorch with experiment tracking and evaluation report",
        "duration": "Estimate: 3-4 weeks",
    },
    "AWS": {
        "resources": ["AWS Skill Builder Cloud Practitioner Essentials", "AWS Well-Architected Serverless Workshop"],
        "exercises": ["Deploy a Lambda + API Gateway endpoint with IAM least-privilege roles", "Store artifacts in S3 with lifecycle policies"],
        "project": "Serverless Cloud Ingestion Pipeline (API Gateway -> Lambda -> S3/DynamoDB) defined with Terraform",
        "duration": "Estimate: 2-4 weeks",
    },
    "SQL": {
        "resources": ["PostgreSQL Official Tutorial", "SQLBolt & Mode SQL Analytics Tutorial"],
        "exercises": ["Write window functions, CTEs, and composite index benchmarks", "Design normalized 3NF schema with foreign keys"],
        "project": "Query-optimised Analytics Warehouse on PostgreSQL/SQLite with automated data quality checks",
        "duration": "Estimate: 1-2 weeks",
    },
}


def _build_deterministic_roadmap_item(gap: Dict[str, Any], target_domain: str) -> Dict[str, Any]:
    skill = gap["skill"]
    priority = gap.get("priority", "MEDIUM")
    rel_internships = gap.get("relevant_internships", [])
    freq = gap.get("frequency", 1)
    ev = gap.get("current_evidence", "not_found")
    ev_label = ev.replace("_", " ").title()

    tpl = _RESOURCE_TEMPLATES.get(skill)
    if tpl:
        resources = tpl["resources"]
        exercises = tpl["exercises"]
        project = tpl["project"]
        duration = tpl["duration"]
    else:
        resources = [
            f"Official {skill} documentation and getting-started guide",
            f"Structured hands-on {skill} workshop focused on {target_domain or 'software engineering'}",
        ]
        exercises = [
            f"Complete 3 practical labs applying {skill} to real {target_domain or 'engineering'} tasks",
            f"Write automated tests and clean README documentation demonstrating {skill}",
        ]
        project = f"End-to-end {target_domain or 'Applied'} Portfolio Project integrating {skill} with measurable benchmarks"
        duration = "Estimate: 2-3 weeks" if priority != "LOW" else "Estimate: 1-2 weeks"

    why = (
        f"Requested across {freq} discovered internship(s)"
        + (f" (including {rel_internships[0]})" if rel_internships else "")
        + f". Strengthening practical proof in {skill} directly raises readiness for your {target_domain or 'target'} roles."
    )

    return {
        "skill": skill,
        "priority": priority,
        "why_it_matters": why,
        "relevant_internships": rel_internships,
        "current_evidence": ev_label,
        "learning_resources": resources,
        "practical_exercises": exercises,
        "suggested_project": project,
        "estimated_duration": duration,
    }


class LearningRoadmapGenerator:
    """Generates actionable, project-first learning roadmaps using LLM with deterministic fallback."""

    def __init__(self, llm_client: Optional[LLMClient] = None) -> None:
        self.llm_client = llm_client

    def generate(
        self,
        *,
        profile: StudentProfile,
        gap_report: Dict[str, Any],
        max_items: int = 8,
    ) -> Dict[str, Any]:
        prioritised_gaps = gap_report.get("prioritised_gaps", [])[:max_items]
        target_domain = ", ".join(profile.preferred_domains) or "Technology & Engineering"
        fingerprint = gap_report.get("fingerprint", "")

        if not prioritised_gaps:
            return {
                "fingerprint": fingerprint,
                "generated_at": utc_now_iso(),
                "generation_mode": "deterministic",
                "summary": "No significant missing skills detected against current discovered internships.",
                "items": [],
            }

        if self.llm_client and self.llm_client.is_configured:
            student_sum = summarize_profile_for_llm(profile)
            llm_res = self.llm_client.generate_learning_roadmap(
                student_summary=student_sum,
                target_domain=target_domain,
                prioritised_gaps=prioritised_gaps,
            )
            if llm_res.ok and isinstance(llm_res.data, LearningRoadmapSchema) and llm_res.data.items:
                items = []
                for it in llm_res.data.items:
                    dur = it.estimated_duration.strip()
                    if not dur.lower().startswith("estimate"):
                        dur = f"Estimate: {dur}"
                    items.append(
                        {
                            "skill": it.skill,
                            "priority": it.priority.upper() if it.priority else "MEDIUM",
                            "why_it_matters": it.why_it_matters,
                            "relevant_internships": it.relevant_internships,
                            "current_evidence": it.current_evidence,
                            "learning_resources": it.learning_resources,
                            "practical_exercises": it.practical_exercises,
                            "suggested_project": it.suggested_project,
                            "estimated_duration": dur,
                        }
                    )
                return {
                    "fingerprint": fingerprint,
                    "generated_at": utc_now_iso(),
                    "generation_mode": "llm",
                    "summary": llm_res.data.summary or "Personalised AI learning roadmap based on live internship gaps.",
                    "items": items,
                }

        items = [_build_deterministic_roadmap_item(g, target_domain) for g in prioritised_gaps]
        return {
            "fingerprint": fingerprint,
            "generated_at": utc_now_iso(),
            "generation_mode": "deterministic",
            "summary": (
                "Prioritised learning roadmap generated deterministically from live internship requirements "
                "(configure LLM_API_KEY for deeper personalised project tailoring)."
            ),
            "items": items,
        }
