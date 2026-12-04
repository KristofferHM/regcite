"""The Streamlit script, run once per interaction. ``regcite serve`` loads the index before it.

Text of an act or of a question is shown as plain text only, never as Markdown or HTML.
"""

import streamlit as st

from regcite.answer import Answer
from regcite.page import (
    MAX_QUESTION,
    Figures,
    Service,
    claim_lines,
    considered_lines,
    current,
    model_line,
    retrieval_line,
    search_lines,
)


def show_claims(answer: Answer, service: Service) -> None:
    st.subheader(f"Answered: {len(answer.claims)} verified quote(s)")
    for number, claim in enumerate(answer.claims, 1):
        where, offsets = claim_lines(claim, service.names)
        with st.container(border=True):
            st.text(f"[{number}] {where}")
            st.code(claim.quote, language=None, wrap_lines=True)
            st.text(offsets)
            with st.expander(f"Read it in article {claim.article}"):
                before, quote, after = service.context(claim)
                if before.strip():
                    st.text(before.strip())
                st.code(quote, language=None, wrap_lines=True)
                if after.strip():
                    st.text(after.strip())


def show_refusal(answer: Answer) -> None:
    if answer.refusal is None:
        return
    with st.container(border=True):
        st.subheader(f"Refused: {answer.refusal.reason.value.replace('_', ' ')}")
        st.text(answer.refusal.explanation)
        st.caption("A refusal is a result: RegCite shows nothing rather than a guess.")


def show_search(answer: Answer, service: Service) -> None:
    st.subheader("How this was produced")
    st.text(model_line(answer))
    st.text(retrieval_line(answer))
    for line in search_lines(answer):
        st.text(line)
    if answer.dropped:
        st.text(f"Withheld because the verifier rejected them: {len(answer.dropped)}")
    if considered := considered_lines(service, answer.search.considered):
        with st.expander(f"Passages considered ({len(considered)})"):
            st.text("\n".join(considered))
    st.text(answer.coverage_note)


def show_figures(figures: Figures, title: str, note: str) -> None:
    st.markdown(f"**{title}**")
    if figures.problem:
        st.text(f"Not available. {figures.problem}")
        return
    st.text(figures.headline)
    if figures.stale:
        st.text("These were measured on another corpus than the one being served.")
    st.caption(note)
    st.table(list(figures.rows))
    st.text("Failing: " + (", ".join(figures.failed) or "none"))
    st.text(f"Read from {figures.source}")


def main() -> None:
    st.set_page_config(page_title="RegCite")
    st.title("RegCite")
    st.write(
        "Quotes from the EU ETS Directive, the MRV Regulation and FuelEU Maritime, each checked"
        " verbatim against the pinned text, or a refusal. Not legal advice."
    )
    service = current()
    if service is None:
        st.error(
            "The corpus and its index are not loaded, so nothing can be answered."
            " Start the page with: uv run regcite serve"
        )
        st.stop()
    with st.form("ask"):
        question = st.text_input(
            "Question",
            max_chars=MAX_QUESTION,
            placeholder="What must the monitoring plan contain?",
        )
        asked = st.form_submit_button("Ask")
    if asked and len(question) <= MAX_QUESTION:
        if question.strip():
            st.session_state["answer"] = service.ask(question)
        else:
            st.session_state.pop("answer", None)
            st.text("Type a question first.")
    answer = st.session_state.get("answer")
    if isinstance(answer, Answer):
        st.text(f"Question: {answer.question}")
        if answer.claims:
            show_claims(answer, service)
        show_refusal(answer)
        show_search(answer, service)
    with st.expander("Measured numbers"):
        answers, agent = service.figures
        show_figures(
            answers,
            "The answers on this page (golden set)",
            "A small set whose failures were used to write the rules, so these are optimistic."
            " They do not judge whether an answer is complete.",
        )
        show_figures(
            agent,
            "The separate agent command (not used by this page)",
            "With the scripted provider the replies are written by hand: this measures the checks"
            " around a model, not a model.",
        )
    st.caption("Source: © European Union, EUR-Lex. Only the Official Journal is authentic.")


main()
