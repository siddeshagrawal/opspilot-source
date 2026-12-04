from html import escape
import streamlit as st
from opspilot.frontend.presentation import human,pipeline_data

NAV=["Overview","New Incident","Workflow Workspace","Knowledge Base","Evaluations"]
LOGO='<div class="brand-mark" role="img" aria-label="OpsPilot logo">OP<i></i></div>'


def navigate(view,workflow_id=None):
    st.session_state["view"]=view
    if workflow_id:st.session_state["workflow_id"]=workflow_id

def brand():st.html('<div class="brand">'+LOGO+'<div><strong>OpsPilot</strong><small>OPERATIONS INTELLIGENCE</small></div></div>')
def header(eyebrow,title,subtitle):st.html(f'<div class="eyebrow">{escape(eyebrow)}</div><h1>{escape(title)}</h1><p class="lede">{escape(subtitle)}</p>')
def badge(status):
    tone="success" if status in {"completed","succeeded","acceptable","live"} else "danger" if status in {"failed","blocked"} else "attention" if status in {"awaiting_approval","reconciliation_required"} else "muted"
    st.html(f'<span class="badge {tone}"><i></i>{escape(human(status))}</span>')
def bullets(items,empty="None recorded."):
    if not items:st.caption(empty)
    for item in items:st.write("• "+str(item))

def facts(items):st.html('<div class="facts">'+''.join(f'<div><small>{escape(str(k))}</small><strong>{escape(human(v))}</strong></div>' for k,v in items.items())+'</div>')

def journey():st.html('<div class="journey" aria-label="Designed workflow">'+''.join('<span>'+escape(v)+'</span>' for v in ["Incident signal","Operational evidence","Independent review","Your decision","Controlled execution"])+'</div>')

def pipeline(view):
    cards=[]
    for i,stage in enumerate(pipeline_data(view),1):
        details=[]
        if stage["duration_ms"] is not None:details.append(f"{stage['duration_ms']/1000:.2f}s recorded")
        if stage["tokens"] is not None:details.append(f"{stage['tokens']:,} tokens")
        model=(stage["model"] or "").replace("gemini-3.5-flash-lite","Gemini 3.5 Flash Lite")
        cards.append(f'<div class="stage {stage["tone"]} {"boundary" if stage["boundary"] else ""}" role="listitem"><div class="stage-top">{i:02d}<span>{escape(stage["status"])}</span></div><strong>{escape(stage["title"])}</strong><small>{escape(model)}</small><p>{escape(" · ".join(details))}</p><small>{escape(" · ".join(stage["notes"]))}</small></div>')
    st.html('<section class="pipeline-wrap"><div class="pipeline-title"><span>LANGGRAPH EXECUTION</span><small>Recorded activity · no simulated progress</small></div><div class="pipeline" role="list">'+''.join(cards)+'</div><div class="loop-note">Evidence gap ↶ query reformulation (maximum 1) &nbsp; · &nbsp; Review feedback ↶ planning revision (maximum 2) &nbsp; · &nbsp; Human approval gates execution</div></section>')

def evidence_badges(ids,evidence):
    lookup={e["evidence_id"]:e for e in evidence};chips=[]
    for key in dict.fromkeys(ids):
        e=lookup.get(key)
        label=(e["title"]+" · "+e["section"]) if e else "Unresolved citation"
        kind={"policy":"Binding policy","runbook":"Advisory runbook","historical":"Historical case"}.get(e.get("document_type"),"Evidence") if e else "Unverified"
        chips.append(f'<span class="evidence-chip"><b>{escape(kind)}</b>{escape(label)}</span>')
    if chips:st.html('<div class="evidence-chips">'+''.join(chips)+'</div>')

def table(rows):
    if not rows:st.caption("No records available.");return
    keys=list(rows[0]);head=''.join('<th>'+escape(str(k))+'</th>' for k in keys)
    body=''.join('<tr>'+''.join('<td>'+escape(str(r.get(k,"")))+'</td>' for k in keys)+'</tr>' for r in rows)
    st.html('<div class="data-table"><table><thead><tr>'+head+'</tr></thead><tbody>'+body+'</tbody></table></div>')

def bars(values,maximum=None):
    maximum=maximum or max(values.values(),default=1) or 1
    for label,value in values.items():st.caption(human(label)+" · "+str(round(value,6)));st.progress(min(1.,max(0.,value/maximum)))

def apply_style():
    st.html("""<style>
    .stApp{background:#091321} .block-container{padding:1.7rem 2rem 3rem;max-width:1640px}header[data-testid=stHeader]{background:transparent}
    h1{font-size:2.15rem!important;letter-spacing:-.045em;line-height:1.15!important;margin-bottom:.45rem!important} h2{letter-spacing:-.025em}h3{font-size:1.1rem!important}
    p{line-height:1.6}.eyebrow{font-size:.68rem;letter-spacing:.16em;color:#62ddc5;font-weight:700;margin-bottom:.6rem;text-transform:uppercase}.lede{color:#b5c5d9;font-size:.94rem;max-width:1080px;margin-bottom:1.2rem}
    [data-testid=stSidebar]{background:#0e1a2b;border-right:1px solid #25354a;min-width:238px!important;max-width:238px!important}[data-testid=stSidebarUserContent]{padding:1.6rem 1rem}.brand{display:flex;align-items:center;gap:.65rem;margin-bottom:.8rem}.brand-mark{width:38px;height:38px;flex-shrink:0;display:grid;place-items:center;border:1px solid #4bddbd;border-radius:11px;color:#8af2d5;background:#153837;font-size:16px;font-weight:750;letter-spacing:-.08em;position:relative}.brand-mark i{position:absolute;right:3px;bottom:3px;width:5px;height:5px;border-radius:50%;background:#e5fff9}.brand strong{font-size:1.45rem;letter-spacing:-.04em}.brand small{display:block;color:#9ab3c9;font-size:.55rem;letter-spacing:.13em}
    [data-testid=stSidebarHeader]{height:32px!important;min-height:32px!important}[data-testid=stSidebarUserContent]{padding-top:1rem!important}[data-testid=stSidebar] hr{margin:.65rem 0!important}
    [data-testid=stSidebar] [role=radiogroup]{gap:.3rem}[data-testid=stSidebar] label{padding:.3rem .45rem;border-radius:6px}[data-testid=stSidebar] label:has(input:checked){background:#183746}
    [data-testid=stCaptionContainer] p{color:#adbed2;font-size:.77rem}[data-testid=stMetric]{background:#111f31;border:1px solid #293c51;border-top:2px solid #4bbba9;border-radius:10px;padding:1rem 1.1rem}[data-testid=stMetricLabel] p{color:#bdcbdc;white-space:normal;font-size:.78rem}[data-testid=stMetricValue] p{font-size:2.5rem!important;line-height:1.25!important;letter-spacing:-.045em}
    .st-key-kpi_approval [data-testid=stMetric]{border-top-color:#edc17a}.st-key-kpi_failures [data-testid=stMetric]{border-top-color:#e89299}.stButton button{border-radius:7px;min-height:2.55rem}code{overflow-wrap:anywhere}[data-testid=stVerticalBlockBorderWrapper]{border-color:#273b51}
    .badge{display:inline-flex;align-items:center;gap:7px;border:1px solid #32465b;border-radius:99px;padding:.3rem .65rem;font-size:.7rem;font-weight:650;margin:.25rem 0 .6rem;background:#162538}.badge i{width:6px;height:6px;border-radius:50%;background:currentColor}.badge.success{color:#7ae2c9}.badge.danger{color:#ffb0b0}.badge.attention{color:#f2ce91}.badge.muted{color:#bbcade}
    .facts{display:flex;gap:1.4rem;flex-wrap:wrap;background:#101e2f;border:1px solid #293c51;border-radius:9px;padding:.8rem 1rem;margin:.1rem 0 .75rem}.facts div{flex:1;min-width:130px}.facts small{display:block;font-size:.67rem;color:#a8bad0;margin-bottom:.2rem}.facts strong{font-size:.95rem;color:#e7f1fb}
    .pipeline-wrap{padding:1rem;border:1px solid #2d4559;border-radius:12px;background:#0e1c2c;margin:.5rem 0 1rem}.pipeline-title{display:flex;justify-content:space-between;gap:1rem;margin-bottom:.8rem;font-size:.65rem;letter-spacing:.13em;color:#7de5cf}.pipeline-title small{letter-spacing:0;color:#afc2d7}.pipeline{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:.55rem}.stage{position:relative;border:1px solid #314256;border-radius:8px;padding:.7rem .6rem;background:#122135;min-height:137px}.stage:not(:last-child):after{content:'›';position:absolute;right:-8px;top:52px;color:#728da8;z-index:1}.stage strong{display:block;font-size:.76rem;line-height:1.3;margin:.6rem 0 .3rem}.stage small{display:block;color:#adbed2;font-size:.63rem;line-height:1.5;overflow-wrap:anywhere}.stage p{font-size:.65rem;color:#c0d4e5;margin:.35rem 0}.stage-top{display:flex;justify-content:space-between;gap:.25rem;color:#a0b4cb;font-size:.6rem}.stage-top span{font-weight:600;text-align:right}.stage.completed{border-top:2px solid #49cdb2}.stage.active{border-top:2px solid #efc779;background:#222b32}.stage.failed,.stage.blocked{border-top:2px solid #ef9b9b}.stage.boundary{border-left:2px solid #e9c079}.loop-note{margin-top:.75rem;font-size:.66rem;color:#b0c5db;line-height:1.6}
    .evidence-chips{display:flex;flex-wrap:wrap;gap:.4rem;margin:.4rem 0 .7rem}.evidence-chip{display:inline-block;max-width:100%;border:1px solid #2e4c5b;background:#102b32;color:#bce9e0;border-radius:6px;padding:.35rem .5rem;font-size:.7rem}.evidence-chip b{display:block;color:#7bd8c4;font-size:.6rem;text-transform:uppercase;letter-spacing:.05em;margin-bottom:.15rem}
    .journey{display:flex;flex-wrap:wrap;gap:.5rem;margin:.5rem 0 1.1rem}.journey span{font-size:.72rem;color:#c7d7e9;padding:.5rem .7rem;border:1px solid #30475b;border-radius:6px;background:#102132}.journey span:not(:last-child):after{content:' →';color:#56cdb6;margin-left:.5rem}.data-table{overflow-x:auto;margin:.5rem 0 1rem}.data-table table{width:100%;border-collapse:collapse;font-size:.78rem}.data-table td,.data-table th{text-align:left;padding:.65rem;border-bottom:1px solid #293b50;vertical-align:top}.data-table th{color:#83dec8;background:#13263a;font-size:.69rem}.data-table tr:nth-child(even){background:#0e1d2e}
    .receipt{padding:1.1rem 1.3rem;border:1px solid #2c7c6b;border-left:4px solid #5de0bd;border-radius:10px;background:#102b2d;margin:.5rem 0 1rem}.receipt .eyebrow{margin-bottom:.4rem}.receipt h2{font-size:1.4rem!important;margin:.2rem 0 .5rem}.receipt p{color:#c6dfda;margin:.3rem 0;font-size:.85rem}.receipt small{color:#a6c9c5}.comparison{width:100%;border-collapse:collapse;font-size:.8rem}.comparison td{padding:.6rem;border-bottom:1px solid #2c4054}.bar-track{background:#1e3148;height:9px;min-width:100px;border-radius:9px}.bar-fill{height:9px;border-radius:9px;background:#56d7bc}.bar-fill.secondary{background:#8daecf}
    @media(max-width:1100px){.pipeline{grid-template-columns:repeat(4,minmax(0,1fr))}.stage:after{display:none}.block-container{padding:1.4rem}.pipeline-title{flex-wrap:wrap}}@media(max-width:750px){.pipeline{grid-template-columns:repeat(2,minmax(0,1fr))}.facts div{min-width:100px}h1{font-size:1.7rem!important}}
    </style>""")
