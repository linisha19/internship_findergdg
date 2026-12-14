"""Page 7B: Personalised Learning Roadmap and Recommended Portfolio Projects."""

from __future__ import annotations

from typing import Optional

import streamlit as st

from config import get_config
from core.learning_roadmap import LearningRoadmapGenerator
from core.llm_client import LLMClient
from database.db import DatabaseManager
from database.models import StudentProfile


def render_learning_roadmap(
    *,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    gap_report: Optional[dict],
) -> None:
    st.subheader("Personalised Learning Roadmap & Resume Projects")

    if not profile or not gap_report:
        st.info("Run a live internship search and review your Skill Gap Dashboard to generate a personalised roadmap.")
        return

    fp = gap_report.get("fingerprint", "")
    roadmap = db.get_learning_roadmap(profile.id, fingerprint=fp)

    col_info, col_btn = st.columns([2.5, 1])
    with col_btn:
        regenerate = st.button("Regenerate Roadmap", type="primary", use_container_width=True)

    if roadmap is None or regenerate:
        with st.spinner("Building prioritised learning roadmap..."):
            cfg = get_config()
            llm = LLMClient(config=cfg, db=db)
            gen = LearningRoadmapGenerator(llm_client=llm)
            roadmap = gen.generate(profile=profile, gap_report=gap_report)
            db.save_learning_roadmap(profile.id, fp, roadmap)

    with col_info:
        st.caption(
            f"Generation Mode: **{roadmap.get('generation_mode', 'deterministic')}** | "
            f"Generated: `{roadmap.get('generated_at', '')[:19]}` | "
            "All learning durations are estimates."
        )

    st.info(roadmap.get("summary", ""))

    items = roadmap.get("items", [])
    if not items:
        st.success("Great alignment — no critical missing skills require roadmap items right now!")
        return

    prio_filter = st.multiselect(
        "Filter by Priority",
        options=["HIGH", "MEDIUM", "LOW"],
        default=["HIGH", "MEDIUM", "LOW"],
    )

    for idx, item in enumerate(items, start=1):
        prio = item.get("priority", "MEDIUM").upper()
        if prio not in prio_filter:
            continue
        badge = {"HIGH": "🔴 HIGH", "MEDIUM": "🟠 MEDIUM", "LOW": "🔵 LOW"}.get(prio, prio)
        with st.expander(
            f"{idx}. {item['skill']} — {badge} PRIORITY | {item.get('estimated_duration', 'Estimate: 2-3 weeks')}",
            expanded=(prio == "HIGH" and idx <= 3),
        ):
            st.write(f"**Current Evidence:** {item.get('current_evidence', 'Not found')}")
            st.write(f"**Why It Matters:** {item.get('why_it_matters', '')}")
            if item.get("relevant_internships"):
                st.write("**Relevant Internships:**", ", ".join(item["relevant_internships"]))
            st.success(f"**Suggested Resume Portfolio Project:** {item.get('suggested_project', '')}")

            c1, c2 = st.columns(2)
            with c1:
                st.markdown("**Practical Implementation Exercises:**")
                for ex in item.get("practical_exercises", []):
                    st.markdown(f"- {ex}")
            with c2:
                st.markdown("**Recommended Learning Resources:**")
                for res in item.get("learning_resources", []):
                    st.markdown(f"- {res}")
