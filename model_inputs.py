import hashlib,json,os
from pathlib import Path
from huggingface_hub import snapshot_download
from run_checks import QWEN_REV,QWEN25_REV,QWEN_WEIGHT_SHA,E
records=[]
files=['config.json','generation_config.json','merges.txt','tokenizer.json','tokenizer_config.json','vocab.json']
for model,rev,weights in [('Qwen/Qwen3-0.6B',QWEN_REV,True),('Qwen/Qwen2.5-1.5B-Instruct',QWEN25_REV,False)]:
    p=Path(snapshot_download(model,revision=rev,allow_patterns=files+(['model.safetensors'] if weights else [])))
    assert p.name==rev
    refs=p.parent.parent/'refs';refs.mkdir(exist_ok=True);(refs/'main').write_text(rev)
    if weights:
        h=hashlib.sha256()
        with (p/'model.safetensors').open('rb') as f:
            for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
        assert h.hexdigest()==QWEN_WEIGHT_SHA
    records.append(dict(model=model,revision=rev,snapshot=str(p),weights=weights,weight_sha256=QWEN_WEIGHT_SHA if weights else None))
(E/'models.json').write_text(json.dumps(records,indent=2)+'\n')
