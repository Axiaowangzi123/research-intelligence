import difflib
import math
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
import httpx, asyncio, math, os, re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

APP_DIR=Path(__file__).resolve().parent
app=FastAPI(title='Research Intelligence', version='1.8.0')
NCBI='https://eutils.ncbi.nlm.nih.gov/entrez/eutils'; OPENALEX='https://api.openalex.org'; NIH='https://api.reporter.nih.gov/v2/projects/search'; BIORXIV='https://api.biorxiv.org/details'
CURRENT_YEAR=datetime.now().year
STOP={'the','a','an','of','and','or','to','in','on','for','with','by','from','via','using','use','role','effect','effects','study','investigate','mechanism','mechanisms','can','does','is','are','be','local'}

class AnalyzeRequest(BaseModel):
    query:str
    pi_name:str|None=None
    institution:str|None=None
    collaborators:str|None=None
class PIResolveRequest(BaseModel):
    pi_name:str
    topic:str|None=None
    institution:str|None=None

class TopicPIRequest(BaseModel):
    topic:str

class AbstractRequest(BaseModel):
    abstract:str
    pi_name:str|None=None
    institution:str|None=None
    collaborators:str|None=None

def clamp(x,lo=0,hi=100): return max(lo,min(hi,int(round(x))))
def terms(q):
    xs=re.findall(r"[A-Za-z][A-Za-z0-9+\-]{2,}",q.lower())
    return [x for x in xs if x not in STOP][:12]
def query_variants(q):
    ts=terms(q); core=' '.join(ts[:8]) or q.strip(); strict=' AND '.join(ts[:6]) if len(ts)>1 else core
    return {'original':q.strip(),'core':core,'strict':strict,'terms':ts}
def growth_score(year_counts):
    vals=[year_counts.get(y,0) for y in sorted(year_counts)]
    if not vals or sum(vals)==0:return 35,0.0
    recent=sum(vals[-2:])/max(1,min(2,len(vals))); prev=sum(vals[-4:-2])/max(1,len(vals[-4:-2])) if len(vals)>=4 else vals[0]
    g=(recent-prev)/max(1,prev); vol=math.log10(sum(vals)+1); return clamp(50+28*math.tanh(g)+8*min(vol,4)),round(g*100,1)
def novelty_score(strict_total,core_total,recent):
    saturation=min(1,math.log10(strict_total+1)/4.5); neighborhood=min(1,math.log10(core_total+1)/5.5); bonus=min(10,math.log10(recent+1)*4)
    return clamp(90-48*saturation-12*neighborhood+bonus)
def application_score(q,work_count,cited):
    z=q.lower(); keys=['therapy','therapeutic','treatment','drug','clinical','diagnostic','biomarker','device','patient','disease','cancer','vaccine','delivery','screening','platform','sensor','material','algorithm','imaging','engineering']
    return clamp(46+7*sum(k in z for k in keys)+math.log10(work_count+1)*5+math.log10(cited+1)*3)
def feasibility_score(q):
    z=q.lower(); hard=['cryo-em','cryoem','single-cell','spatial transcriptomics','clinical trial','human trial','large animal','nonhuman primate','longitudinal cohort']; med=['animal','mouse','mice','proteomics','metabolomics','rna-seq','sequencing','organoid','microfluidic','super-resolution','machine learning','deep learning']
    return clamp(84-12*sum(k in z for k in hard)-5*sum(k in z for k in med),25,92)

async def pubmed_count(c,q,y=None):
    p={'db':'pubmed','term':q,'retmode':'json','retmax':0}
    if y:p.update({'datetype':'pdat','mindate':str(y),'maxdate':str(y)})
    r=await c.get(f'{NCBI}/esearch.fcgi',params=p,timeout=18);r.raise_for_status();return int(r.json()['esearchresult']['count'])
async def pubmed_sample(c,q,n=10):
    r=await c.get(f'{NCBI}/esearch.fcgi',params={'db':'pubmed','term':q,'retmode':'json','retmax':n,'sort':'pub date'},timeout=18);r.raise_for_status();ids=r.json()['esearchresult'].get('idlist',[])
    if not ids:return []
    s=await c.get(f'{NCBI}/esummary.fcgi',params={'db':'pubmed','id':','.join(ids),'retmode':'json'},timeout=18);s.raise_for_status();data=s.json()['result'];return [{'pmid':i,'title':data.get(i,{}).get('title',''),'journal':data.get(i,{}).get('fulljournalname') or data.get(i,{}).get('source',''),'date':data.get(i,{}).get('pubdate','')} for i in ids]
async def openalex_search(c,q,n=100):
    p={'search':q,'per-page':min(n,100),'mailto':'research-intelligence@example.com'}; key=os.getenv('OPENALEX_API_KEY');
    if key:p['api_key']=key
    r=await c.get(f'{OPENALEX}/works',params=p,timeout=22);r.raise_for_status();return r.json()
async def nih_search(c,q,n=15):
    payload={'criteria':{'advanced_text_search':{'operator':'and','search_field':'projecttitle,abstracttext,terms','search_text':q},'include_active_projects':True},'offset':0,'limit':n,'sort_field':'project_start_date','sort_order':'desc'}
    r=await c.post(NIH,json=payload,timeout=25);r.raise_for_status();return r.json()
async def preprints_recent(c,q,days=365,nmax=120):
    end=datetime.now().date();start=end-timedelta(days=days); out=[]
    for server in ('biorxiv','medrxiv'):
        cursor=0
        while cursor<nmax:
            u=f'{BIORXIV}/{server}/{start.isoformat()}/{end.isoformat()}/{cursor}'
            r=await c.get(u,timeout=25);r.raise_for_status();j=r.json(); batch=j.get('collection',[])
            if not batch:break
            out.extend([{**x,'server':server} for x in batch]); cursor+=len(batch)
            if len(batch)<30:break
    ts=terms(q)
    def sim(x):
        text=((x.get('title') or '')+' '+(x.get('abstract') or '')).lower(); return sum(t in text for t in ts)/max(1,len(ts))
    hits=[x for x in out if sim(x)>=max(.25,2/max(1,len(ts)))]; hits.sort(key=lambda x:(sim(x),x.get('date','')),reverse=True)
    return hits[:12]

def analyze_oa(raw):
    works=raw.get('results',[]); labs={}; authors=Counter(); cited=0; topics=Counter()
    for w in works:
        y=w.get('publication_year'); wc=w.get('cited_by_count',0) or 0;cited+=wc
        for t in (w.get('topics') or [])[:4]:
            if t.get('display_name'):topics[t['display_name']]+=1
        for a in w.get('authorships') or []:
            an=(a.get('author') or {}).get('display_name');
            if an:authors[an]+=1
            for ins in a.get('institutions') or []:
                nm=ins.get('display_name')
                if not nm:continue
                row=labs.setdefault(nm,{'institution':nm,'papers':0,'recent':0,'citations':0,'authors':Counter()});row['papers']+=1;row['citations']+=wc
                if y and y>=CURRENT_YEAR-2:row['recent']+=1
                if an:row['authors'][an]+=1
    maxp=max([x['papers'] for x in labs.values()] or [1]);maxc=max([x['citations'] for x in labs.values()] or [1]); rows=[]
    for x in labs.values():
        activity=clamp(30+38*x['papers']/maxp+18*x['recent']/max(1,x['papers'])+14*math.log10(x['citations']+1)/max(1,math.log10(maxc+1)))
        rows.append({'institution':x['institution'],'papers':x['papers'],'recent':x['recent'],'citations':x['citations'],'top_authors':[a for a,_ in x['authors'].most_common(3)],'activity_score':activity})
    rows.sort(key=lambda x:(x['activity_score'],x['papers']),reverse=True)
    return {'works':works,'labs':rows[:15],'authors':[{'name':a,'sample_papers':n} for a,n in authors.most_common(15)],'topics':[{'name':a,'sample_mentions':n} for a,n in topics.most_common(10)],'cited_by':cited}
def parse_nih(raw):
    out=[]
    for x in raw.get('results',[])[:15]:
        pis=x.get('principal_investigators') or []; names=[]
        for p in pis:
            nm=p.get('full_name') or ' '.join(filter(None,[p.get('first_name'),p.get('last_name')]))
            if nm:names.append(nm)
        org=x.get('organization') or {}
        out.append({'title':x.get('project_title',''),'project_num':x.get('project_num',''),'pis':names,'org':org.get('org_name',''),'start':x.get('project_start_date',''),'end':x.get('project_end_date',''),'award':x.get('award_amount') or 0,'url':x.get('project_detail_url') or ''})
    return out

def pub_tier(score):
    if score>=82:return {'label':'High ceiling','current':'Strong field / high-impact specialty potential','stretch':'Top-tier potential only if decisive causal and broad validation are added'}
    if score>=68:return {'label':'Moderate–high','current':'Solid to strong specialty-journal potential','stretch':'Can move upward with mechanism, independent models and in vivo/human validation'}
    if score>=52:return {'label':'Moderate','current':'Specialty-journal range','stretch':'Needs clearer novelty and stronger causal evidence to raise the ceiling'}
    return {'label':'Limited currently','current':'Publication path likely depends on reframing or stronger evidence','stretch':'Resolve novelty/feasibility bottlenecks before expanding'}



def _contains(z, terms):
    return sum(1 for t in terms if t in z)

def _score(v):
    return int(max(0, min(100, round(v))))

def scientific_impact_features(text):
    """
    First-layer scientific impact model.
    This intentionally separates conceptual value from evidence maturity.
    It is still a prototype: external field data will later replace some text-derived priors.
    """
    z = text.lower()
    words = re.findall(r"\b[a-zA-Z][a-zA-Z0-9\-]+\b", text)
    n = len(words)

    # ---- 1) HOTNESS ----
    # Placeholder prior from topic signals in the abstract. When a landscape is available,
    # this score is blended with live PubMed/OpenAlex trend data.
    hot_terms = [
        'single-cell','spatial transcriptomics','spatial biology','artificial intelligence',
        'machine learning','immunotherapy','crispr','organoid','tumor microenvironment',
        'cell-cell communication','neuron','glioma','microbiome','epigenetic','rna modification',
        'proteomics','metabolomics','gene therapy','aging','senescence','liquid biopsy',
        'precision medicine','synthetic biology','molecular glue','protein degradation'
    ]
    hotness = 42 + 6*_contains(z, hot_terms)

    # ---- 2) TIMELINESS ----
    timing_terms = [
        'emerging','recent','newly','first','now','currently','unmet','remains unknown',
        'poorly understood','critical need','urgent','rapidly','new technology','new approach',
        'recent advances','despite advances','still unknown','limited understanding'
    ]
    timeliness = 44 + 7*_contains(z, timing_terms)
    if 130 <= n <= 400:
        timeliness += 4

    # ---- 3) IMPORTANCE ----
    importance_terms = [
        'essential','critical','fundamental','major','central','key','clinically relevant',
        'therapeutic','survival','mortality','disease progression','treatment resistance',
        'metastasis','recurrence','development','homeostasis','organ function','public health',
        'unmet need','lethal','fatal','incurable','aggressive','burden'
    ]
    importance = 40 + 7*_contains(z, importance_terms)

    # ---- 4) BREAKTHROUGH POTENTIAL ----
    breakthrough_terms = [
        'unexpected','previously unknown','unrecognized','new paradigm','paradigm',
        'redefine','challenges the view','challenges current','changes our understanding',
        'conceptual','new mechanism','new principle','first evidence','first demonstration',
        'reveals that','uncovers that','establishes that','demonstrates that',
        'unexpectedly','surprisingly','rewires','reprograms'
    ]
    breakthrough = 36 + 9*_contains(z, breakthrough_terms)

    # ---- 5) NOVELTY ----
    novelty_terms = [
        'novel','first','previously unknown','previously unrecognized','newly identified',
        'discover','discovered','identify','identified','uncover','uncovered','reveal',
        'new mechanism','new role','new function','new pathway','new interaction',
        'not previously','for the first time'
    ]
    novelty = 38 + 8*_contains(z, novelty_terms)

    # ---- 6) ORIGINALITY ----
    # Focus on non-obvious connections and conceptual recombination.
    originality_terms = [
        'unexpected','surprising','noncanonical','non-canonical','unanticipated',
        'cross-talk','crosstalk','links','connects','couples','bridges',
        'spatially restricted','local translation','compartment-specific',
        'new framework','new principle','previously unrelated','orthogonal',
        'emergent','collective behavior','network communication'
    ]
    originality = 36 + 9*_contains(z, originality_terms)

    # Generic anti-incremental penalty
    incremental_terms = [
        'correlates with','associated with','expression of','higher expression',
        'lower expression','biomarker only','retrospective analysis','database analysis'
    ]
    incremental = _contains(z, incremental_terms)
    breakthrough -= 6*incremental
    originality -= 5*incremental

    return {
        'word_count': n,
        'hotness': _score(hotness),
        'timeliness': _score(timeliness),
        'importance': _score(importance),
        'breakthrough': _score(breakthrough),
        'novelty': _score(novelty),
        'originality': _score(originality),
    }

def evidence_maturity_features(text):
    z = text.lower()
    n = len(re.findall(r"\b[a-zA-Z][a-zA-Z0-9\-]+\b", text))

    mechanism = 34 + 7*_contains(z, [
        'mechanism','mediates','required for','necessary','sufficient','drives','controls',
        'regulates','through','via','dependent on','interaction','binds','complex'
    ])
    causality = 28 + 9*_contains(z, [
        'knockout','knockdown','depletion','inhibition','overexpression','rescue',
        'restored','loss-of-function','gain-of-function','genetic deletion','pharmacological inhibition'
    ])
    breadth = 30 + 7*_contains(z, [
        'multiple models','independent model','two models','three models','orthogonal',
        'multi-omic','single-cell','spatial','proteomic','transcriptomic','imaging',
        'mass spectrometry','sequencing','biochemical','functional assay'
    ])
    validation = 26 + 10*_contains(z, [
        'validated','validation','independent cohort','independent dataset','rescue',
        'replicated','confirmed','second model','multiple models'
    ])
    generality = 30 + 8*_contains(z, [
        'across','multiple','general','conserved','diverse','different cell types',
        'independent models','patient-derived','primary cells','multiple species'
    ])
    invivo = 20 + 13*_contains(z, ['in vivo','mouse','mice','murine','xenograft','animal model'])
    human = 18 + 12*_contains(z, ['patient','patients','human','clinical','biopsy','cohort','survival'])
    translational = 28 + 8*_contains(z, [
        'therapeutic','treatment','drug','target','clinical','biomarker','diagnostic',
        'response','resistance','survival','efficacy'
    ])
    completeness = 40 + (10 if 130 <= n <= 400 else 0) + 5*_contains(z, [
        'we found','we show','we demonstrate','our results','together','collectively',
        'these findings','suggest that','establish'
    ])

    return {
        'mechanistic_depth': _score(mechanism),
        'causal_evidence': _score(causality),
        'evidence_breadth': _score(breadth),
        'validation_depth': _score(validation),
        'generality': _score(generality),
        'in_vivo': _score(invivo),
        'human_relevance': _score(human),
        'translational_value': _score(translational),
        'story_completeness': _score(completeness),
    }

def impact_band_v04(conceptual, maturity):
    # Separates "idea ceiling" from current evidence readiness.
    ceiling = 0.72*conceptual + 0.28*maturity
    if ceiling >= 88:
        return {'range':'25–40+','tier':'Exceptional / top-tier potential','p_gt10':94,'p_gt20':72,'p_gt30':42}
    if ceiling >= 80:
        return {'range':'18–30','tier':'Very high potential','p_gt10':90,'p_gt20':55,'p_gt30':24}
    if ceiling >= 72:
        return {'range':'12–22','tier':'High-impact field potential','p_gt10':78,'p_gt20':30,'p_gt30':10}
    if ceiling >= 62:
        return {'range':'8–15','tier':'Moderate–high potential','p_gt10':56,'p_gt20':12,'p_gt30':3}
    return {'range':'<10','tier':'Needs stronger conceptual or evidentiary support','p_gt10':24,'p_gt20':4,'p_gt30':1}




def _norm_name(s):
    s=(s or '').lower().strip()
    s=re.sub(r'[^a-z0-9\s\-]', ' ', s)
    s=re.sub(r'\s+',' ',s)
    return s

def _name_similarity(a,b):
    a=_norm_name(a); b=_norm_name(b)
    if not a or not b:
        return 0
    seq=difflib.SequenceMatcher(None,a,b).ratio()
    at=set(a.split()); bt=set(b.split())
    jac=len(at&bt)/max(1,len(at|bt))
    exact=1.0 if a==b else 0.0
    return _score(100*(0.55*seq+0.30*jac+0.15*exact))

def _topic_tokens(text):
    toks=set(re.findall(r'[A-Za-z][A-Za-z0-9\-]{2,}', (text or '').lower()))
    stop={
        'the','and','for','with','from','that','this','into','using','study','research',
        'role','effect','effects','mechanism','mechanisms','analysis','project','whether',
        'through','between','within','their','have','has','are','was','were','will','could',
        'may','can','our','show','shows','demonstrate','demonstrates'
    }
    return {t for t in toks if t not in stop}

async def _author_recent_works(author_id, topic_text='', n=25):
    """Fetch recent works for an author and compute topic overlap + fingerprint."""
    if not author_id:
        return {'works':[],'topic_relevance':0,'recent_relevant_works':0,'fingerprint':[]}
    aid=author_id.split('/')[-1]
    params={
        'filter':f'author.id:{aid}',
        'per-page':min(n,50),
        'sort':'publication_date:desc'
    }
    headers={'User-Agent':'ResearchIntelligence/0.9'}
    async with httpx.AsyncClient(timeout=20, headers=headers) as client:
        r=await client.get('https://api.openalex.org/works', params=params)
        r.raise_for_status()
        data=r.json()

    toks=_topic_tokens(topic_text)
    works=[]
    relevant=0
    overlap_scores=[]
    fingerprint=[]
    current_year=datetime.now().year

    for w in data.get('results',[])[:n]:
        title=w.get('title') or ''
        concepts=' '.join((c.get('display_name') or '') for c in (w.get('concepts') or [])[:15])
        hay=(title+' '+concepts).lower()
        overlap=sum(1 for t in toks if t in hay) if toks else 0
        denom=max(1,min(8,len(toks)))
        rel=min(100, 25 + 12*overlap) if toks else 50
        overlap_scores.append(rel)
        year=w.get('publication_year') or 0
        if overlap>=1 and year>=current_year-4:
            relevant+=1
        if title and len(fingerprint)<8:
            fingerprint.append(title)
        works.append({
            'title':title,
            'year':year,
            'doi':w.get('doi'),
            'cited_by_count':w.get('cited_by_count') or 0,
            'topic_overlap':rel
        })
    topic_rel=_score(sum(overlap_scores[:10])/max(1,len(overlap_scores[:10]))) if overlap_scores else 0
    # Infer research directions from recurring OpenAlex concepts/titles.
    concept_counts={}
    for w in data.get('results',[])[:n]:
        for c in (w.get('concepts') or [])[:12]:
            nm=(c.get('display_name') or '').strip()
            sc=float(c.get('score') or 0)
            if nm and sc>=0.25:
                concept_counts[nm]=concept_counts.get(nm,0)+sc
    directions=[
        x[0] for x in sorted(concept_counts.items(), key=lambda kv:kv[1], reverse=True)
        if x[0].lower() not in {'medicine','biology','chemistry','computer science'}
    ][:8]

    total_recent_citations=sum((w.get('cited_by_count') or 0) for w in data.get('results',[])[:n])
    avg_recent_citations=round(total_recent_citations/max(1,len(data.get('results',[])[:n])),1)

    return {
        'works':works,
        'topic_relevance':topic_rel,
        'recent_relevant_works':relevant,
        'fingerprint':fingerprint[:8],
        'research_directions':directions,
        'recent_sample_citations':total_recent_citations,
        'avg_recent_citations':avg_recent_citations
    }


async def verify_pi_pubmed(pi_name, institution_hint='', topic_text=''):
    """Independent PubMed identity evidence using name + affiliation/topic."""
    name=(pi_name or '').strip()
    inst=(institution_hint or '').strip()
    topic=(topic_text or '').strip()
    if not name:
        return {'score':0,'count':0,'evidence':[]}

    terms=[f'"{name}"[Author]']
    if inst:
        terms.append(f'({inst}[Affiliation])')
    if topic:
        # Keep the query broad enough for NCBI but use topic as supporting evidence.
        words=[w for w in re.findall(r'[A-Za-z][A-Za-z0-9-]{3,}',topic) if w.lower() not in {'with','from','using','development','project'}][:5]
        if words:
            terms.append('('+' OR '.join(f'{w}[Title/Abstract]' for w in words)+')')
    query=' AND '.join(terms)

    headers={'User-Agent':'ResearchIntelligence/1.3'}
    async with httpx.AsyncClient(timeout=20,headers=headers) as client:
        r=await client.get('https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi',
                           params={'db':'pubmed','term':query,'retmode':'json','retmax':8,'sort':'date'})
        r.raise_for_status()
        js=r.json()
        ids=(js.get('esearchresult') or {}).get('idlist') or []
        count=int((js.get('esearchresult') or {}).get('count') or 0)
        evidence=[]
        if ids:
            s=await client.get('https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi',
                               params={'db':'pubmed','id':','.join(ids),'retmode':'json'})
            if s.status_code==200:
                sj=s.json().get('result') or {}
                for pmid in ids[:5]:
                    item=sj.get(pmid) or {}
                    evidence.append({
                        'pmid':pmid,
                        'title':item.get('title') or '',
                        'journal':item.get('fulljournalname') or item.get('source') or '',
                        'date':item.get('pubdate') or ''
                    })

    # Strong affiliation-specific PubMed hits are excellent disambiguation evidence.
    score=_score(min(100, 35 + 14*min(count,4))) if count else 0
    return {'score':score,'count':count,'query':query,'evidence':evidence}

def _primary_institution(candidate, institution_hint=''):
    insts=candidate.get('institutions') or []
    hint=(institution_hint or '').lower().strip()
    if hint and insts:
        ranked=sorted(insts,key=lambda i:difflib.SequenceMatcher(None,hint,i.lower()).ratio(),reverse=True)
        return ranked[0]
    return insts[0] if insts else ''


async def resolve_pi_openalex(pi_name, topic_text='', institution_hint=''):
    """
    Researcher entity resolution.
    Generates multiple OpenAlex candidates, then scores identity confidence
    using name, institution, topic fingerprint, ORCID presence, publication record,
    and recent-work relevance. It does NOT select candidates[0] blindly.
    """
    name=(pi_name or '').strip()
    if not name:
        return {'resolved':False,'candidates':[],'selected':None,'confidence':0}

    headers={'User-Agent':'ResearchIntelligence/0.9'}
    params={'search':name,'per-page':10}
    async with httpx.AsyncClient(timeout=20, headers=headers) as client:
        r=await client.get('https://api.openalex.org/authors', params=params)
        r.raise_for_status()
        data=r.json()

    candidates=[]
    for a in data.get('results',[])[:10]:
        insts=[]
        for aff in (a.get('affiliations') or [])[:6]:
            inst=aff.get('institution') or {}
            nm=inst.get('display_name')
            if nm and nm not in insts:
                insts.append(nm)

        works_count=a.get('works_count') or 0
        cited=a.get('cited_by_count') or 0
        hidx=((a.get('summary_stats') or {}).get('h_index') or 0)

        recent=await _author_recent_works(a.get('id'), topic_text, n=25)
        topic_rel=recent.get('topic_relevance',0)

        name_score=_name_similarity(name,a.get('display_name') or '')
        hint=(institution_hint or '').lower().strip()
        if hint:
            sims=[difflib.SequenceMatcher(None,hint,i.lower()).ratio() for i in insts]
            # substring matching is a strong signal: "Heidelberg" should match
            # "Heidelberg University" / "University Hospital Heidelberg".
            for i in insts:
                il=i.lower()
                if hint in il or il in hint:
                    sims.append(1.0)
            inst_score=_score(100*max(sims or [0]))
        else:
            # no hint: neutral rather than bonus
            inst_score=50 if insts else 35

        orcid_score=80 if a.get('orcid') else 45
        record_score=_score(
            0.45*min(100,12+15*math.log10(cited+1)) +
            0.30*min(100,10+2.25*hidx) +
            0.25*min(100,18+18*math.log10(works_count+1))
        )

        # Identity confidence primarily about matching the correct person.
        if hint:
            identity_conf=_score(
                .34*name_score +
                .32*inst_score +
                .20*topic_rel +
                .06*orcid_score +
                .08*record_score
            )
        else:
            identity_conf=_score(
                .46*name_score +
                .20*topic_rel +
                .10*orcid_score +
                .14*record_score +
                .10*inst_score
            )

        citation_component=_score(min(100, 12 + 15*math.log10(cited+1)))
        productivity_component=_score(min(100, 18 + 18*math.log10(works_count+1)))
        h_component=_score(min(100, 10 + 2.25*hidx))
        citation_efficiency=_score(min(100, 20 + 18*math.log10((cited/max(1,works_count))+1)))

        authority=_score(
            .38*citation_component +
            .27*h_component +
            .18*productivity_component +
            .17*citation_efficiency
        )
        topic_authority=_score(.55*authority + .45*topic_rel)
        authority_class=(
            'Field-defining / elite' if topic_authority>=88 else
            'Highly authoritative' if topic_authority>=78 else
            'Established authority' if topic_authority>=66 else
            'Moderate authority' if topic_authority>=52 else
            'Emerging / limited authority'
        )

        candidates.append({
            'openalex_id':a.get('id'),
            'name':a.get('display_name'),
            'orcid':a.get('orcid'),
            'institutions':insts,
            'works_count':works_count,
            'cited_by_count':cited,
            'h_index':hidx,
            'name_match':name_score,
            'institution_match':inst_score,
            'topic_relevance':topic_rel,
            'identity_confidence':identity_conf,
            'recent_relevant_works':recent.get('recent_relevant_works',0),
            'publication_fingerprint':recent.get('fingerprint',[]),
            'research_directions':recent.get('research_directions',[]),
            'recent_sample_citations':recent.get('recent_sample_citations',0),
            'avg_recent_citations':recent.get('avg_recent_citations',0),
            'citations_per_work':round(cited/max(1,works_count),1),
            'field_authority':authority,
            'topic_specific_authority':topic_authority,
            'authority_class':authority_class,
            'authority_summary':(
                f"{authority_class}. "
                f"Topic relevance {topic_rel}/100; "
                f"{cited:,} total citations; h-index {hidx}; "
                f"{works_count:,} indexed works."
            ),
            'authority_metrics':{
                'citation_strength':citation_component,
                'h_index_strength':h_component,
                'publication_productivity':productivity_component,
                'citation_efficiency':citation_efficiency,
                'topic_relevance':topic_rel
            }
        })

    for c in candidates:
        c['primary_institution']=_primary_institution(c,institution_hint)

    # Rank by identity confidence first, then topic-specific authority.
    candidates=sorted(
        candidates,
        key=lambda x:(x['identity_confidence'],x['topic_specific_authority']),
        reverse=True
    )

    selected=candidates[0] if candidates else None
    # Require reasonable confidence; otherwise ask user to choose.
    resolved=bool(selected and selected['identity_confidence']>=85)
    ambiguous=False
    if len(candidates)>=2 and selected:
        if abs(selected['identity_confidence']-candidates[1]['identity_confidence'])<10:
            ambiguous=True
            resolved=False

    return {
        'resolved':resolved,
        'ambiguous':ambiguous,
        'selected':selected if resolved else None,
        'best_candidate':selected,
        'confidence':selected['identity_confidence'] if selected else 0,
        'candidates':candidates[:5]
    }


async def infer_related_pis_from_topic(topic_text):
    """
    Discover related senior authors/PIs using direct topic relevance first,
    then recent activity and authority. Fame alone cannot dominate ranking.
    """
    q=(topic_text or '').strip()
    if not q:
        return []
    headers={'User-Agent':'ResearchIntelligence/0.9'}
    params={'search':q,'per-page':50,'sort':'relevance_score:desc'}
    async with httpx.AsyncClient(timeout=25, headers=headers) as client:
        r=await client.get('https://api.openalex.org/works', params=params)
        r.raise_for_status()
        data=r.json()

    seen={}
    current_year=datetime.now().year
    toks=_topic_tokens(q)

    for w in data.get('results',[]):
        title=(w.get('title') or '')
        concepts=' '.join((c.get('display_name') or '') for c in (w.get('concepts') or [])[:15])
        hay=(title+' '+concepts).lower()
        overlap=sum(1 for t in toks if t in hay) if toks else 0
        direct_similarity=_score(min(100,30+12*overlap))
        year=w.get('publication_year') or 0
        citations=w.get('cited_by_count') or 0

        auths=w.get('authorships') or []
        if not auths:
            continue
        # Use last author as senior-author proxy, but keep this explicit.
        a=auths[-1]
        author=a.get('author') or {}
        nm=author.get('display_name')
        aid=author.get('id')
        if not nm or not aid:
            continue

        insts=[]
        for inst in (a.get('institutions') or [])[:3]:
            if inst.get('display_name') and inst.get('display_name') not in insts:
                insts.append(inst['display_name'])

        rec=seen.setdefault(aid,{
            'openalex_id':aid,'name':nm,'institutions':insts,
            'relevant_works':0,'recent_relevant_works':0,'sample_titles':[],
            'direct_similarity_sum':0,'direct_similarity_n':0,'citation_signal':0
        })
        rec['relevant_works']+=1
        rec['direct_similarity_sum']+=direct_similarity
        rec['direct_similarity_n']+=1
        rec['citation_signal']+=math.log10(citations+1)
        if year and year>=current_year-3:
            rec['recent_relevant_works']+=1
        if len(rec['sample_titles'])<3 and title:
            rec['sample_titles'].append(title)

    ranked=[]
    for rec in seen.values():
        direct=rec['direct_similarity_sum']/max(1,rec['direct_similarity_n'])
        recent=_score(min(100,35+12*rec['recent_relevant_works']))
        citation=_score(min(100,25+10*rec['citation_signal']))
        # Authority deliberately limited to 15% here.
        related_score=_score(.50*direct + .25*recent + .15*rec['relevant_works']*10 + .10*citation)
        rec['direct_topic_similarity']=_score(direct)
        rec['recent_activity_score']=recent
        rec['authority_signal']=citation
        rec['related_pi_score']=related_score
        ranked.append(rec)

    ranked=sorted(ranked,key=lambda x:x['related_pi_score'],reverse=True)
    return ranked[:12]

def ecosystem_from_resolved_pi(resolved, institution='', collaborators=''):
    """
    Build ecosystem score from a resolved OpenAlex author candidate.
    """
    cand=(resolved or {}).get('selected') or {}
    if not cand:
        return scientific_ecosystem_features('', institution, collaborators, '')
    inst=(institution or '').strip()
    collab=(collaborators or '').strip()
    collab_names=[x.strip() for x in re.split(r'[,;\n]+',collab) if x.strip()]

    authority=cand.get('topic_specific_authority',50)
    metrics=cand.get('authority_metrics') or {}
    track=_score(
        .35*cand.get('field_authority',50) +
        .25*metrics.get('citation_strength',50) +
        .20*metrics.get('h_index_strength',50) +
        .20*metrics.get('publication_productivity',50)
    )
    collaborator_support=min(82, 38+8*len(collab_names))
    platform_advantage=60 if (inst or cand.get('institutions')) else 40
    network_position=_score(.5*authority + .5*min(100,35+2*cand.get('h_index',0)))

    score=_score(.30*authority+.25*track+.18*collaborator_support+.15*platform_advantage+.12*network_position)
    return {
        'score':score,
        'status':'Verified against public OpenAlex author data',
        'dimensions':[
            {'name':'PI field authority','score':authority},
            {'name':'Lab track record','score':track},
            {'name':'Senior collaborator support','score':collaborator_support},
            {'name':'Institutional / platform advantage','score':platform_advantage},
            {'name':'Network position','score':network_position},
        ],
        'verified':True,
        'resolved_pi':cand,
        'authority_class':cand.get('authority_class','Unclassified'),
        'authority_metrics':cand.get('authority_metrics',{}),
        'note':'Public-data estimate based on OpenAlex identity, citation/productivity statistics and topic relevance. It does not infer private reviewer/editor relationships.'
    }


def scientific_ecosystem_features(pi_name='', institution='', collaborators='', topic_text=''):
    """
    v0.5 prototype ecosystem model.
    It deliberately does NOT infer private editor/reviewer relationships.
    In this offline prototype, user-supplied PI/context creates a conservative context score.
    A later version will replace this with OpenAlex/NIH-derived field-authority evidence.
    """
    pi=(pi_name or '').strip()
    inst=(institution or '').strip()
    collab=(collaborators or '').strip()

    has_pi = bool(pi)
    has_inst = bool(inst)
    collab_names = [x.strip() for x in re.split(r'[,;\n]+', collab) if x.strip()]

    # Conservative priors: supplying a famous-sounding name does not automatically earn prestige.
    authority = 50 if has_pi else 35
    track_record = 48 if has_pi else 35
    collaborator_support = min(75, 35 + 8*len(collab_names))
    platform_advantage = 52 if has_inst else 38
    network_position = min(72, 38 + (8 if has_pi else 0) + 5*len(collab_names))

    score = _score(
        .30*authority + .25*track_record + .18*collaborator_support +
        .15*platform_advantage + .12*network_position
    )

    status = (
        'Context supplied — public-data verification needed' if (has_pi or has_inst or collab_names)
        else 'Not assessed — add PI/lab context'
    )
    return {
        'score':score,
        'status':status,
        'dimensions':[
            {'name':'PI field authority','score':authority},
            {'name':'Lab track record','score':track_record},
            {'name':'Senior collaborator support','score':collaborator_support},
            {'name':'Institutional / platform advantage','score':platform_advantage},
            {'name':'Network position','score':network_position},
        ],
        'verified':False,
        'note':'v0.5 does not infer prestige from a name alone. These are conservative context priors until PI/lab authority is verified against public publication, grant and collaboration data.'
    }


def publication_predict_from_abstract(text, landscape=None, pi_name='', institution='', collaborators=''):
    impact = scientific_impact_features(text)
    evidence = evidence_maturity_features(text)
    ecosystem = scientific_ecosystem_features(pi_name, institution, collaborators, text)

    # Blend live landscape data when available.
    hotness = impact['hotness']
    novelty = impact['novelty']
    if landscape:
        if 'hotness' in landscape:
            hotness = _score(0.35*impact['hotness'] + 0.65*landscape['hotness'])
        if 'novelty' in landscape:
            novelty = _score(0.45*impact['novelty'] + 0.55*landscape['novelty'])

    conceptual_dims = [
        ('Hotness', hotness),
        ('Timeliness', impact['timeliness']),
        ('Importance', impact['importance']),
        ('Breakthrough potential', impact['breakthrough']),
        ('Novelty', novelty),
        ('Originality', impact['originality']),
    ]

    # Importance / breakthrough / originality carry more weight than "hotness".
    conceptual = _score(
        0.12*hotness +
        0.14*impact['timeliness'] +
        0.20*impact['importance'] +
        0.22*impact['breakthrough'] +
        0.16*novelty +
        0.16*impact['originality']
    )

    evidence_dims = [
        ('Mechanistic depth', evidence['mechanistic_depth']),
        ('Causal evidence', evidence['causal_evidence']),
        ('Evidence breadth', evidence['evidence_breadth']),
        ('Validation depth', evidence['validation_depth']),
        ('Generality', evidence['generality']),
        ('In vivo evidence', evidence['in_vivo']),
        ('Human relevance', evidence['human_relevance']),
        ('Translational value', evidence['translational_value']),
        ('Story completeness', evidence['story_completeness']),
    ]

    # Avoid universally forcing human or in-vivo evidence to dominate.
    maturity = _score(
        0.18*evidence['mechanistic_depth'] +
        0.18*evidence['causal_evidence'] +
        0.15*evidence['evidence_breadth'] +
        0.14*evidence['validation_depth'] +
        0.12*evidence['generality'] +
        0.07*evidence['in_vivo'] +
        0.05*evidence['human_relevance'] +
        0.05*evidence['translational_value'] +
        0.06*evidence['story_completeness']
    )

    blind_score = _score(0.72*conceptual + 0.28*maturity)
    # Ecosystem may affect realization, visibility and execution, but must never redefine scientific quality.
    context_present = bool((pi_name or '').strip() or (institution or '').strip() or (collaborators or '').strip())
    ecosystem_lift = _score((ecosystem['score'] - 50) * 0.16) if context_present else 0
    real_world_score = _score(blind_score + ecosystem_lift)
    band = impact_band_v04(conceptual, maturity)

    # Conceptual ceiling can be high even if current evidence is incomplete.
    conceptual_ceiling = (
        'Exceptional' if conceptual >= 88 else
        'Very High' if conceptual >= 80 else
        'High' if conceptual >= 70 else
        'Moderate' if conceptual >= 58 else
        'Limited'
    )
    evidence_ceiling = (
        'Manuscript-ready / strong' if maturity >= 82 else
        'Strong but incomplete' if maturity >= 70 else
        'Moderate / key gaps remain' if maturity >= 58 else
        'Early / incomplete'
    )

    weak_concept = sorted(conceptual_dims, key=lambda x:x[1])[:2]
    weak_evidence = sorted(evidence_dims, key=lambda x:x[1])[:3]
    strengths = sorted(conceptual_dims + evidence_dims, key=lambda x:x[1], reverse=True)[:5]

    uplift = []
    if evidence['causal_evidence'] < 65:
        uplift.append({'addition':'Stronger causal perturbation / rescue','effect':'substantial'})
    if evidence['validation_depth'] < 65:
        uplift.append({'addition':'Independent validation or second model','effect':'moderate–substantial'})
    if evidence['generality'] < 65:
        uplift.append({'addition':'Broader generalization across models or systems','effect':'moderate'})
    if evidence['in_vivo'] < 55 and evidence['translational_value'] >= 45:
        uplift.append({'addition':'Causal in vivo validation','effect':'substantial'})
    if evidence['human_relevance'] < 55 and evidence['translational_value'] >= 55:
        uplift.append({'addition':'Human/clinical validation','effect':'substantial'})
    if impact['breakthrough'] < 65:
        uplift.append({'addition':'Sharpen the conceptual claim: what changes current understanding?','effect':'potentially substantial'})
    if not uplift:
        uplift.append({'addition':'Broader conceptual generalization','effect':'moderate'})

    return {
        'version':'1.3',
        'conceptual_impact_score': conceptual,
        'evidence_maturity_score': maturity,
        'publication_score': real_world_score,
        'blind_scientific_score': blind_score,
        'real_world_publication_score': real_world_score,
        'authority_lift': real_world_score - blind_score,
        'scientific_ecosystem': ecosystem,
        'estimated_if_band': band['range'],
        'tier': band['tier'],
        'conceptual_ceiling': conceptual_ceiling,
        'evidence_ceiling': evidence_ceiling,
        'probabilities':{
            'if_gt_10': band['p_gt10'],
            'if_gt_20': band['p_gt20'],
            'if_gt_30': band['p_gt30']
        },
        'conceptual_dimensions':[{'name':n,'score':s} for n,s in conceptual_dims],
        'evidence_dimensions':[{'name':n,'score':s} for n,s in evidence_dims],
        'strengths':[{'name':n,'score':s} for n,s in strengths],
        'conceptual_limiters':[{'name':n,'score':s} for n,s in weak_concept],
        'evidence_limiters':[{'name':n,'score':s} for n,s in weak_evidence],
        'uplift': uplift,
        'note':'v0.4 experimental model. The first layer estimates conceptual scientific impact (hotness, timeliness, importance, breakthrough potential, novelty and originality). Evidence maturity is scored separately. IF bands remain broad decision-support estimates, not guaranteed journal impact factors.'
    }



def project_input_specificity(q):
    words=re.findall(r"\b[A-Za-z][A-Za-z0-9\-]+\b", q or '')
    n=len(words)
    z=(q or '').lower()
    groups=[
        ['glioma','cancer','disease','tumor','neuron','cell','mouse','patient'],
        ['mechanism','pathway','translation','metabolism','signaling','interaction','development'],
        ['using','via','crispr','single-cell','spatial','proteomics','imaging','sequencing'],
        ['therapeutic','treatment','drug','survival','function','communication','growth']
    ]
    components=sum(1 for g in groups if any(t in z for t in g))
    score=_score(min(100,20+min(45,n*3)+components*9))
    label='High' if score>=80 else 'Moderate' if score>=58 else 'Low'
    return score,label

def project_publication_intelligence(q, hot, nov, appsc, feas, publication, competition, ecosystem_score=50):
    idea=scientific_impact_features(q)
    conceptual=_score(
        .16*hot + .14*idea['timeliness'] + .22*idea['importance'] +
        .22*idea['breakthrough'] + .14*nov + .12*idea['originality']
    )
    blind=_score(.58*conceptual + .15*feas + .14*appsc + .13*publication)
    authority_lift=int(round((ecosystem_score-50)*0.28))
    real=_score(blind + authority_lift)
    specificity,specificity_label=project_input_specificity(q)
    confidence=_score(.55*specificity + .20*(40+hot/2) + .15*(40+nov/2) + .10*(70 if ecosystem_score!=50 else 45))
    if specificity<55:
        confidence=min(confidence,48)

    center=real
    p_top=max(2,min(70,int((center-62)*1.9))) if center>62 else 2
    p_20_40=max(5,min(55,int((center-48)*1.25)))
    p_10_20=max(10,min(60,int(62-abs(center-68)*0.8)))
    p_lt10=max(3,100-p_top-p_20_40-p_10_20)
    total=max(1,p_top+p_20_40+p_10_20+p_lt10)
    probs={
        'top_tier_gt40':round(100*p_top/total),
        'if_20_40':round(100*p_20_40/total),
        'if_10_20':round(100*p_10_20/total),
        'if_lt10':round(100*p_lt10/total)
    }
    probs['if_10_20'] += 100-sum(probs.values())

    ceiling=(
        'Exceptional / multidisciplinary potential' if real>=88 else
        'Very high / elite field-journal potential' if real>=80 else
        'High-impact field-journal potential' if real>=70 else
        'Moderate publication ceiling' if real>=58 else
        'Early / insufficiently specified'
    )
    return {
        'conceptual_impact':conceptual,
        'blind_project_impact':blind,
        'real_world_project_impact':real,
        'authority_lift':authority_lift,
        'publication_ceiling':ceiling,
        'prediction_confidence':confidence,
        'input_specificity':specificity,
        'input_specificity_label':specificity_label,
        'journal_tier_probabilities':probs,
        'impact_dimensions':[
            {'name':'Hotness','score':hot},
            {'name':'Timeliness','score':idea['timeliness']},
            {'name':'Importance','score':idea['importance']},
            {'name':'Breakthrough potential','score':idea['breakthrough']},
            {'name':'Novelty','score':nov},
            {'name':'Originality','score':idea['originality']}
        ]
    }


def interpret_project_result(q, pubintel, ecosystem, competition, scoop, feasibility, application, novelty, hotness):
    eco=ecosystem or {}
    eco_score=eco.get('score',50)
    blind=pubintel.get('blind_project_impact',0)
    real=pubintel.get('real_world_project_impact',0)
    lift=pubintel.get('authority_lift',0)
    dims={x['name']:x['score'] for x in pubintel.get('impact_dimensions',[])}

    strengths=[]
    weaknesses=[]
    for name,score in sorted(dims.items(), key=lambda kv:kv[1], reverse=True):
        if score>=72 and len(strengths)<4:
            strengths.append({'name':name,'score':score})
    for name,score in sorted(dims.items(), key=lambda kv:kv[1]):
        if score<65 and len(weaknesses)<4:
            weaknesses.append({'name':name,'score':score})

    if eco_score>=85:
        lab_text='The PI/lab ecosystem is a major positive factor and materially raises the probability of realizing the project’s publication ceiling.'
    elif eco_score>=70:
        lab_text='The PI/lab ecosystem provides a meaningful publication and execution advantage.'
    elif eco_score>=55:
        lab_text='The PI/lab ecosystem is supportive but not a dominant publication advantage.'
    else:
        lab_text='The scientific idea carries more weight than the current PI/lab ecosystem; strategic collaboration or platform support could improve execution.'

    if lift>=10:
        lift_text=f'PI/lab context adds a substantial +{lift} points to real-world publication potential.'
    elif lift>=4:
        lift_text=f'PI/lab context adds a moderate +{lift} points to real-world publication potential.'
    elif lift>0:
        lift_text=f'PI/lab context adds a small +{lift} point uplift.'
    elif lift<0:
        lift_text=f'PI/lab context currently reduces the real-world realization estimate by {abs(lift)} points.'
    else:
        lift_text='PI/lab context does not materially change the current estimate.'

    risks=[]
    if competition>=72: risks.append('High direct competition may compress the novelty window.')
    if scoop>=72: risks.append('Scooping risk is high; differentiation and speed are important.')
    if feasibility<60: risks.append('Technical feasibility may limit execution.')
    if novelty<58: risks.append('The current framing may be too close to existing literature.')
    if not risks: risks.append('No single dominant execution risk was detected from the current public-data screen.')

    actions=[]
    if novelty<70: actions.append('Sharpen the specific knowledge gap and differentiate the central claim from adjacent published work.')
    if dims.get('Breakthrough potential',0)<70: actions.append('Strengthen the conceptual claim: explain what current model of the field would change if the hypothesis is true.')
    if feasibility<70: actions.append('Reduce technical bottlenecks or secure a collaborator/platform before committing major resources.')
    if application<65: actions.append('Clarify the biological, clinical, or technological consequence of the discovery.')
    if competition>=70: actions.append('Prioritize experiments that create a unique mechanistic or technological moat.')
    if eco_score<70: actions.append('Consider adding a field-leading collaborator or complementary platform if scientifically justified.')
    if not actions: actions.append('Focus on causal validation, generalization across models, and a clean mechanistic story.')

    overall_text=(
        'Very strong' if real>=85 else
        'Strong' if real>=75 else
        'Promising but needs refinement' if real>=65 else
        'Moderate / uncertain' if real>=55 else
        'Early / weakly supported'
    )

    return {
        'overall_assessment':overall_text,
        'why_this_score':[
            f'Blind scientific/project potential: {blind}/100.',
            f'PI/Lab Ecosystem Advantage: {eco_score}/100.',
            lift_text,
            f'Competition: {competition}/100; Scooping risk: {scoop}/100.'
        ],
        'lab_factor_analysis':lab_text,
        'strengths':strengths,
        'weaknesses':weaknesses,
        'key_risks':risks,
        'recommended_actions':actions[:5]
    }



def top_journal_probability_model(pubintel, ecosystem, competition, scoop):
    """
    Heuristic publication-tier probability model.
    Uses current project impact + PI/lab ecosystem + competition/scooping risk.
    IF bands are journal-level reference bands, not predictions of article citations.
    """
    sci=pubintel.get('blind_project_impact',50)
    real=pubintel.get('real_world_project_impact',50)
    conf=pubintel.get('prediction_confidence',40)
    eco=(ecosystem or {}).get('score',50)

    # Latent publication strength. PI/lab factor is intentionally material here.
    latent=.48*sci + .27*eco + .25*real
    risk_penalty=max(0,competition-65)*.10 + max(0,scoop-65)*.10
    latent=max(0,min(100,latent-risk_penalty))

    # Logistic exceedance curves for increasingly selective IF bands.
    def logistic(x, midpoint, scale):
        return 100/(1+math.exp(-(x-midpoint)/scale))

    p10=logistic(latent,57,8.5)
    p20=logistic(latent,69,7.5)
    p30=logistic(latent,77,6.8)
    p40=logistic(latent,83,6.0)
    p50=logistic(latent,88,5.3)

    # Reduce certainty when input specificity / evidence confidence is weak.
    shrink=.55 + .45*(conf/100)
    p10*=shrink; p20*=shrink; p30*=shrink; p40*=shrink; p50*=shrink

    # nested probabilities must be monotonic
    vals=[p10,p20,p30,p40,p50]
    for i in range(1,len(vals)):
        vals[i]=min(vals[i],vals[i-1])
    p10,p20,p30,p40,p50=vals

    # Exclusive bands.
    bands={
        '<10':round(max(0,100-p10)),
        '10–20':round(max(0,p10-p20)),
        '20–30':round(max(0,p20-p30)),
        '30–40':round(max(0,p30-p40)),
        '40–50':round(max(0,p40-p50)),
        '>50':round(max(0,p50)),
    }
    diff=100-sum(bands.values())
    bands['10–20']+=diff

    top_prob=round(p40)
    nature_like=round(p50)
    if top_prob>=45:
        verdict='Serious top-journal candidate'
    elif top_prob>=25:
        verdict='Top-journal plausible, but key evidence is still needed'
    elif top_prob>=10:
        verdict='High-impact specialist journal is currently more likely'
    else:
        verdict='Top-journal probability is currently low'

    return {
        'model':'v1.6 heuristic probabilistic tier model',
        'latent_publication_strength':round(latent),
        'prob_if_gt_10':round(p10),
        'prob_if_gt_20':round(p20),
        'prob_if_gt_30':round(p30),
        'prob_if_gt_40':top_prob,
        'prob_if_gt_50':nature_like,
        'exclusive_if_bands':bands,
        'top_journal_probability':top_prob,
        'nature_scale_probability':nature_like,
        'verdict':verdict,
        'confidence':conf,
        'note':'Probabilities are model-based decision-support estimates, not empirical acceptance rates.'
    }


async def analyze_live(q, pi_name='', institution='', collaborators=''):
    pi_resolution={'resolved':False,'candidates':[]}
    selected_pi=None
    if (pi_name or '').strip():
        pi_resolution=await resolve_pi_openalex(pi_name, q, institution or '')
        pubmed_verify=await verify_pi_pubmed(pi_name,institution or '',q)
        pi_resolution['pubmed_verification']=pubmed_verify
        if pi_resolution.get('best_candidate'):
            b=pi_resolution['best_candidate']
            combined=_score(.78*b.get('identity_confidence',0)+.22*pubmed_verify.get('score',0))
            b['cross_source_confidence']=combined
            if combined>=88 and (not pi_resolution.get('ambiguous')) and (not institution or b.get('institution_match',0)>=70):
                pi_resolution['resolved']=True
                pi_resolution['selected']=b
            else:
                pi_resolution['resolved']=False
                pi_resolution['selected']=None
        if pi_resolution.get('resolved') and pi_resolution.get('selected'):
            selected_pi=pi_resolution['selected']
            if not (institution or '').strip() and selected_pi.get('institutions'):
                institution=selected_pi['institutions'][0]
    inferred_pis=await infer_related_pis_from_topic(q)

    v=query_variants(q);years=list(range(CURRENT_YEAR-5,CURRENT_YEAR+1)); headers={'User-Agent':'ResearchIntelligence/0.2 academic prototype'}
    async with httpx.AsyncClient(headers=headers,follow_redirects=True) as c:
        tasks=[pubmed_count(c,v['strict'],y) for y in years]+[pubmed_count(c,v['strict']),pubmed_count(c,v['core']),pubmed_sample(c,v['strict'],10),openalex_search(c,v['strict'],100),nih_search(c,v['core'],15),preprints_recent(c,v['core'])]
        rs=await asyncio.gather(*tasks,return_exceptions=True)
    errs=[]; yc={}
    for y,r in zip(years,rs[:6]): yc[y]=0 if isinstance(r,Exception) else r
    idx=6
    def get(default,label):
        nonlocal idx
        r=rs[idx];idx+=1
        if isinstance(r,Exception):errs.append(label);return default
        return r
    strict_total=get(sum(yc.values()),'PubMed strict search unavailable');core_total=get(strict_total,'PubMed broad search unavailable');papers=get([],'PubMed evidence unavailable');oa_raw=get({'results':[],'meta':{'count':0}},'OpenAlex unavailable');nih_raw=get({'results':[]},'NIH RePORTER unavailable');preprints=get([],'bioRxiv/medRxiv unavailable')
    oa=analyze_oa(oa_raw); oa_count=(oa_raw.get('meta') or {}).get('count',0) or 0; grants=parse_nih(nih_raw)
    hot,growth=growth_score(yc); nov=novelty_score(strict_total,max(core_total,oa_count),sum(list(yc.values())[-2:])); appsc=application_score(q,max(core_total,oa_count),oa['cited_by']); feas=feasibility_score(q)
    grant_signal=min(100,len(grants)*9); pre_signal=min(100,len(preprints)*11); lab_signal=oa['labs'][0]['activity_score'] if oa['labs'] else 25
    competition=clamp(.35*hot+.25*(100-nov)+.18*lab_signal+.12*grant_signal+.10*pre_signal)
    scoop=clamp(.30*competition+.25*hot+.20*grant_signal+.20*pre_signal+.05*max(0,growth))
    cpw=oa['cited_by']/max(1,len(oa['works'])); publication=clamp(.30*hot+.35*nov+.20*appsc+15*math.tanh(cpw/35)); overall=clamp(.20*hot+.22*nov+.18*appsc+.17*feas+.13*publication+.10*(100-competition))
    rec='GO' if overall>=78 and competition<72 else 'MODIFY & PURSUE' if overall>=62 else 'HOLD / VALIDATE FIRST' if overall>=48 else 'NO-GO FOR NOW'
    risks=[]
    if scoop>=72:risks.append('Scooping risk is high based on recent public activity, grants and/or preprints.')
    if competition>=72:risks.append('Multiple public signals indicate a crowded competitive landscape.')
    if nov<58:risks.append('Novelty is constrained by a dense set of closely related public records.')
    if feas<60:risks.append('Execution may depend on technically demanding or long-cycle methods.')
    if not risks:risks=['No single dominant risk emerged from the current public-data screen.']
    window='IMMEDIATE' if scoop>=85 else 'NARROW' if scoop>=70 else 'MODERATE' if scoop>=50 else 'WIDE'
    ecosystem = ecosystem_from_resolved_pi(pi_resolution, institution, collaborators) if selected_pi else scientific_ecosystem_features(pi_name, institution, collaborators, q)
    pubintel = project_publication_intelligence(q, hot, nov, appsc, feas, publication, competition, ecosystem.get('score',50))
    interpretation = interpret_project_result(q, pubintel, ecosystem, competition, scoop, feas, appsc, nov, hot)
    topjournal = top_journal_probability_model(pubintel, ecosystem, competition, scoop)
    return {'version':'1.8.0','query':q,'query_plan':v,'overall':overall,'recommendation':rec,
        'project_conceptual_impact':pubintel['conceptual_impact'],
        'blind_project_impact':pubintel['blind_project_impact'],
        'real_world_project_impact':pubintel['real_world_project_impact'],
        'project_authority_lift':pubintel['authority_lift'],
        'project_impact_tier':pubintel['publication_ceiling'],
        'project_impact_dimensions':pubintel['impact_dimensions'],
        'project_ecosystem':ecosystem,
        'pi_resolution':pi_resolution,
        'inferred_related_pis':inferred_pis,
        'publication_intelligence':pubintel,
        'interpretation':interpretation,
        'top_journal_analysis':topjournal,
        'scores':{'hotness':hot,'novelty':nov,'application':appsc,'feasibility':feas,'publication_potential':publication,'competition':competition,'scooping':scoop},'metrics':{'pubmed_strict':strict_total,'pubmed_broad':core_total,'openalex_total':oa_count,'publication_growth_pct':growth,'active_grants':len(grants),'recent_preprints':len(preprints),'citations_per_sample_work':round(cpw,1)},'trend':[{'year':y,'count':yc[y]} for y in years],'papers':papers,'labs':oa['labs'],'authors':oa['authors'],'topics':oa['topics'],'grants':grants,'preprints':preprints,'competition_window':window,'publication_tier':pub_tier(publication),'risks':risks,'errors':errs,'method_note':'v0.2 uses stricter query decomposition plus PubMed, OpenAlex, NIH RePORTER and bioRxiv/medRxiv public signals. Scores are decision-support heuristics, not probabilities or guarantees; lab activity does not reveal unpublished work.'}

@app.post('/api/analyze')
async def analyze(req:AnalyzeRequest):
    q=req.query.strip()
    if len(q)<3:return {'error':'Please enter a more specific research question.'}
    try:return await analyze_live(q, req.pi_name or '', req.institution or '', req.collaborators or '')
    except Exception as e:return {'error':f'Analysis failed: {e}'}

@app.post('/api/predict-publication')
async def predict_publication(req:AbstractRequest):
    text=req.abstract.strip()
    if len(text)<120:
        return {'error':'Please paste a fuller abstract (at least ~120 characters).'}
    result=publication_predict_from_abstract(text, pi_name=req.pi_name or '', institution=req.institution or '', collaborators=req.collaborators or '')
    if (req.pi_name or '').strip():
        resolution=await resolve_pi_openalex(req.pi_name, text, req.institution or '')
        if resolution.get('candidates'):
            resolution['selected']=resolution['candidates'][0]
            eco=ecosystem_from_resolved_pi(resolution, req.institution or '', req.collaborators or '')
            blind=result.get('blind_scientific_score', result.get('publication_score',0))
            lift=_score((eco['score']-50)*0.16)
            result['scientific_ecosystem']=eco
            result['authority_lift']=lift
            result['real_world_publication_score']=_score(blind+lift)
            result['publication_score']=result['real_world_publication_score']
            result['pi_resolution']=resolution
    return result


@app.post('/api/resolve-pi')
async def resolve_pi(req:PIResolveRequest):
    inst=req.institution or ''
    result=await resolve_pi_openalex(req.pi_name, req.topic or '', inst)
    pubmed=await verify_pi_pubmed(req.pi_name,inst,req.topic or '')
    result['pubmed_verification']=pubmed

    best=result.get('best_candidate')
    if best:
        # Cross-source verification can strengthen a candidate, but never rescue
        # a serious institution mismatch.
        if inst and best.get('institution_match',0)<70:
            result['resolved']=False
            result['selected']=None
            result['verification_status']='Institution mismatch — not verified'
        else:
            combined=_score(.78*best.get('identity_confidence',0)+.22*pubmed.get('score',0))
            best['cross_source_confidence']=combined
            if combined>=88 and (not result.get('ambiguous')):
                result['resolved']=True
                result['selected']=best
                result['confidence']=combined
                result['verification_status']='Verified across OpenAlex + PubMed'
            elif combined>=78:
                result['resolved']=False
                result['selected']=None
                result['verification_status']='Likely match — confirmation required'
            else:
                result['resolved']=False
                result['selected']=None
                result['verification_status']='Ambiguous — confirmation required'
    return result

@app.post('/api/infer-related-pis')
async def infer_pis(req:TopicPIRequest):
    return {'pis':await infer_related_pis_from_topic(req.topic)}

@app.get('/api/health')
def health():return {'ok':True,'version':'1.3.0'}
app.mount('/static',StaticFiles(directory=APP_DIR/'static'),name='static')
@app.get('/')
def root():return FileResponse(APP_DIR/'static'/'index.html')
