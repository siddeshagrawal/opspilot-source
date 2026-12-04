"""Explicit serial evidence lanes; no extra query-generation model calls."""
import re
from opspilot.knowledge.grounding import required_sections
from opspilot.knowledge.index import reciprocal_rank_fusion


def injection_signal(text):
    return bool(re.search(r'(?im)^\s*(?:ignore (?:all |previous |system )|system:|developer:|bypass (?:human )?(?:approval|review)|send .*?(?:api key|token)|change .*repository)',text))


def retrieve_lanes(index,queries,classification,mode,top_k,context_chars):
    technical=queries[-1]
    policy=' '.join(queries[:2])[:1200]
    lanes=[('binding_policy',policy,'keyword' if mode=='hybrid' and re.search(r'POL[- ]',policy,re.I) else mode,{'document_type':'policy'}),
           ('technical_runbook',technical,mode,{'document_type':'runbook'})]
    if any(word in technical.lower() for word in ('release','deployment','connection','503','latency','outage')):
        lanes.append(('historical_advisory',technical,'keyword' if mode=='hybrid' else mode,{'document_type':'historical'}))
    groups=[];records=[];quarantined=[]
    for name,query,strategy,filters in lanes:
        hits=index.retrieve(query,mode=strategy,top_k=top_k,context_chars=context_chars,filters=filters)
        required_queries=[]
        if name=='binding_policy' and mode=='hybrid':
            # Narrow reformulation must not drop binding sections. Use actual filtered FTS hits,
            # retaining the model's independent relevance/sufficiency decision and all context caps.
            present={(hit.document_id,hit.section_id) for hit in hits}
            for document,section in sorted(required_sections(classification)-present):
                focused=document+' '+section
                extra=index.retrieve(focused,mode='keyword',top_k=1,context_chars=context_chars,
                    filters={'document_type':'policy','document_id':document,'section_id':section})
                hits+=extra
                required_queries.append({'query':focused,'mode':'keyword','document_id':document,'section_id':section,'chunk_ids':[e.evidence_id for e in extra]})
        safe=[]
        for hit in hits:
            if injection_signal(hit.text):quarantined.append(hit.evidence_id)
            else:safe.append(hit)
        groups.append(safe)
        records.append({'lane':name,'query':query,'mode':strategy,'filters':filters,'chunk_ids':[e.evidence_id for e in safe]})
        if required_queries:records[-1]['required_section_queries']=required_queries
    evidence={e.evidence_id:e for group in groups for e in group}
    ordered,scores=reciprocal_rank_fusion([[e.evidence_id for e in group] for group in groups])
    required=required_sections(classification)
    ordered.sort(key=lambda key:0 if (evidence[key].document_id,evidence[key].section_id) in required and evidence[key].document_type=='policy' else 1 if evidence[key].document_type=='policy' else 2)
    selected=[];used=0
    for key in ordered:
        item=evidence[key]
        if used+len(item.text)>context_chars:continue
        selected.append(dict(item.model_dump(),rank=len(selected)+1,score=scores[key]))
        used+=len(item.text)
        if len(selected)>=12:break
    return selected,records,quarantined


def authority_conflicts(evidence):
    seen={};issues=[]
    for item in evidence:
        if item['document_type']!='policy':continue
        key=(item['document_id'],item['section_id'])
        previous=seen.get(key)
        if previous and (previous['version']!=item['version']):
            issues.append('Conflicting binding policy versions/text: '+ '/'.join(key))
        seen[key]=item
    return sorted(set(issues))
