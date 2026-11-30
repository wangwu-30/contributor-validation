import json,requests
from transformers import AutoTokenizer
from tests.utils import RemoteOpenAIServer
from run_checks import QWEN_REV,E
model='Qwen/Qwen3-0.6B';prompt='The capital of France is'
expected=AutoTokenizer.from_pretrained(model,revision=QWEN_REV).encode(prompt)
args=['--revision',QWEN_REV,'--tokenizer-revision',QWEN_REV,'--max-model-len','1024','--max-num-seqs','4','--enforce-eager','--compilation-config','{"custom_ops":["none"]}']
with RemoteOpenAIServer(model,args,max_wait_seconds=600) as server:
    r=requests.post(server.url_for('/tokenize'),json={'model':model,'prompt':prompt},timeout=120)
    record=dict(status=r.status_code,body=r.text,expected_ids=expected,args=args)
    # evidence_capture records the real request/response and service exit.
    assert r.status_code==200,r.text
    assert r.json()['tokens']==expected
