import base64,hashlib,io,tarfile
from pathlib import Path
root=Path('evidence');buf=io.BytesIO()
with tarfile.open(fileobj=buf,mode='w:gz') as archive:
    for p in sorted(root.rglob('*')):
        if p.is_file():archive.add(p,arcname=str(p),recursive=False)
data=buf.getvalue()
print('VALIDATION_EVIDENCE_SHA256='+hashlib.sha256(data).hexdigest())
print('VALIDATION_EVIDENCE_BYTES='+str(len(data)))
print('VALIDATION_EVIDENCE_BASE64_BEGIN')
encoded=base64.b64encode(data).decode()
for start in range(0,len(encoded),4096):print(encoded[start:start+4096])
print('VALIDATION_EVIDENCE_BASE64_END')
