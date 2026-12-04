import streamlit as st

from opspilot.knowledge.ingestion import load_corpus

from opspilot.frontend.components import header,table,journey,facts

def render(client):

    header("Intelligence / Knowledge", "Operational evidence, with provenance.", "Binding policies guide decisions. Advisory runbooks inform response. Historical cases provide context.")

    status=client.knowledge()

    a,b,c=st.columns(3);a.metric("Index","Ready" if status.get("ready") else "Not ready");b.metric("Indexed documents",status.get("documents","—"));c.metric("Indexed chunks",status.get("chunks","—"))

    st.code(status.get("embedding_provider","Unknown provider"),wrap_lines=True)

    if not status.get("ready"):st.warning(status.get("reason","Index unavailable"))

    settings=client.settings

    st.caption(f"Configured retrieval: {settings.opspilot_retrieval_mode} · top-k {settings.opspilot_retrieval_top_k} · context cap {settings.opspilot_context_chars:,} characters")

    st.html('<div class="journey"><span>Semantic meaning + BM25 keywords</span><span>Reciprocal Rank Fusion</span><span>Evidence assessment</span></div>')
    st.subheader("Source corpus inventory")

    st.caption("Trusted local source files, read-only. Index readiness/counts above come from the authenticated backend; inventory may differ if source files changed since ingestion.")

    chunks=load_corpus(settings.opspilot_knowledge_dir)

    docs={c["document_id"]:{k:c[k] for k in ["document_id","title","document_type","version","effective_date","source_path"]} for c in chunks}

    table([{
        "Document":d["title"],"Class":{"policy":"Binding policy","runbook":"Advisory runbook","historical":"Historical example"}[d["document_type"]],"Version":d["version"],"Effective date":d["effective_date"],"Source":d["source_path"]
        } for d in docs.values()])

    with st.container(border=True):

        st.subheader("Two retrieval signals. One bounded context.")

        st.write("Semantic retrieval uses embeddings to find related meaning. SQLite FTS5 BM25 finds precise operational keywords. Reciprocal Rank Fusion combines their ranked lists and deduplicates chunks.")

        st.caption("Fusion scores are ranking signals, not confidence probabilities. Deterministic embeddings are a test double, not learned semantic retrieval. No index rebuild is available from this UI.")

