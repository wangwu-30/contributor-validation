"""Frozen CPU recipe. Run only after coordinator review/registration."""
import argparse, base64, hashlib, io, json, os, pathlib, shutil, signal, subprocess, sys, tarfile, time, urllib.request, zipfile
BASE = '6d779a4ff1f8d1e5dd4c7990bb8c314f40b9cba5'
PATCH_SHA = '63858973a47863563fa536abf6bcff7e3025d962507c64b98467f1dea7e4987d'
WHEEL_COMMIT = '94e09ea83c2bc6fcdf169fe80694dfb9b97f14c1'
WHEEL_NAME = 'vllm-0.34.1rc1.dev353+g94e09ea83.cpu-cp38-abi3-manylinux_2_39_x86_64.whl'
QWEN_REV = 'c1899de289a04d12100db370d81485cdf75e47ca'
QWEN25_REV = '989aa7980e4cf806f80c7fef2b1adb7bc71aa306'
QWEN_WEIGHT_SHA = 'f47f71177f32bcd101b7573ec9171e6a57f4f4d31148d38e382306f42996874b'
ROOT = pathlib.Path(__file__).resolve().parent
SRC = ROOT/'source/checkout'
E = ROOT/'evidence'
E.mkdir(exist_ok=True)

def save(name, value):
    (E/name).write_text(json.dumps(value,indent=2)+'\n')

def run(name, cmd, *, expected=(0,), seconds=1200, env=None):
    start=time.time()
    with (E/(name+'.log')).open('xb') as log:
        p=subprocess.Popen(cmd,cwd=SRC,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        try: code=p.wait(seconds)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid,signal.SIGTERM)
            try:p.wait(10)
            except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
            code=124
    result=dict(command=cmd,exit_code=code,seconds=time.time()-start,timed_out=code==124)
    if code not in expected:save('failure.json',dict(stage=name,exit_code=code,failure_kind='unclassified_requires_log_review'))
    save(name+'.json',result)
    if code not in expected:raise RuntimeError(name+' returned '+str(code))
    return result

def digest(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def setup():
    assert sys.version_info[:3]==(3,12,12)
    assert subprocess.check_output(['git','rev-parse','HEAD'],cwd=SRC,text=True).strip()==BASE
    assert digest(ROOT/'product.patch')==PATCH_SHA
    # Conservative peak: dependencies+temporary unpack 12 GiB, source/native 2,
    # wheel/model/cache 3, build/setup/evidence margin 3. Never delete SDKs.
    volumes={}
    for path in (ROOT,pathlib.Path(os.environ['RUNNER_TEMP']),pathlib.Path(sys.prefix),pathlib.Path(os.environ['HF_HOME'])):
        path.mkdir(parents=True,exist_ok=True)
        dev=path.stat().st_dev
        if dev not in volumes:
            free=shutil.disk_usage(path).free
            volumes[dev]=dict(path=str(path),free_bytes=free,peak_estimate_bytes=20*2**30,
                remaining_floor_bytes=5*2**30,allowed=free>=25*2**30)
    save('disk-guard.json',list(volumes.values()))
    if not all(v['allowed'] for v in volumes.values()):
        raise RuntimeError('Standard runner lacks required per-volume headroom; no paid fallback or SDK deletion')
    run('apt-refresh',['sudo','apt-get','update'],seconds=300)
    run('numa-runtime',['sudo','apt-get','install','-y','--no-install-recommends','libnuma1=2.0.18-1ubuntu0.24.04.1'])
    run('numa-version',['dpkg-query','-W','libnuma1'])
    run('apply',['git','apply',str(ROOT/'product.patch')])
    before=subprocess.check_output(['git','show',BASE+':tools/recipes/recipe_json_to_vllm_config.py'],cwd=SRC)
    (E/'baseline-converter.py').write_bytes(before)
    (E/'pytest_converter.py').write_text('import os\nfrom pathlib import Path\ndef pytest_collection_modifyitems(items):\n for item in items:\n  if hasattr(item.module,"RECIPE_CONVERTER"): item.module.RECIPE_CONVERTER=Path(os.environ["CHECK_CONVERTER"])\n')
    wheel=ROOT/'runtime'/WHEEL_NAME
    wheel.parent.mkdir(exist_ok=True)
    url='https://wheels.vllm.ai/'+WHEEL_COMMIT+'/'+WHEEL_NAME.replace('+','%2B')
    urllib.request.urlretrieve(url,wheel)
    spec=json.loads((ROOT/'linux-wheel.json').read_text())
    assert digest(wheel)==spec['sha256']
    save('wheel-verification.json',dict(commit=WHEEL_COMMIT,sha256=digest(wheel),bytes=wheel.stat().st_size))
    run('dependencies',[sys.executable,'-m','pip','install','--no-cache-dir','--no-deps','--report',str(E/'pip-install-report.json'),'-r',str(ROOT/'requirements-linux.lock')],seconds=1800)
    os.environ.update(VLLM_TARGET_DEVICE='cpu',VLLM_USE_PRECOMPILED='1',VLLM_PRECOMPILED_WHEEL_LOCATION=str(wheel),SETUPTOOLS_SCM_PRETEND_VERSION='0.34.1rc1.dev346+g6d779a4ff',VLLM_USE_RUST_FRONTEND='0')
    run('editable',[sys.executable,'-m','pip','install','--no-build-isolation','--no-deps','-e','.'])
    # setup.py's precompiled allowlist omits x86 CPU ISA siblings and bundled
    # shared libraries. Extract only native wheel artifacts, never Python files.
    with zipfile.ZipFile(wheel) as z:
        names=[n for n in z.namelist() if (n.startswith('vllm/') and ('.so' in pathlib.PurePosixPath(n).name)) or n.startswith('vllm.libs/')]
        for n in names:
            assert not n.startswith('/') and '..' not in pathlib.PurePosixPath(n).parts
            target=SRC/n;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(z.read(n))
        save('native-wheel-artifacts.json',names)
    run('pip-check',[sys.executable,'-m','pip','check'])
    run('freeze',[sys.executable,'-m','pip','freeze','--all'])
    run('model-download',[sys.executable,str(ROOT/'model_inputs.py')],seconds=1200)

def checks():
    assert subprocess.check_output(['git','rev-parse','HEAD'],cwd=SRC,text=True).strip()==BASE
    os.environ.update(PYTHONPATH=os.pathsep.join((str(SRC),str(ROOT),str(E))),HF_HUB_OFFLINE='1',VLLM_TARGET_DEVICE='cpu',VLLM_USE_RUST_FRONTEND='0',VLLM_CPU_OMP_THREADS_BIND='nobind',OMP_NUM_THREADS='4',VLLM_CPU_KVCACHE_SPACE='1')
    # CPU wheel's bundled libiomp is selected exactly as upstream CPU startup docs.
    import sysconfig
    lib=pathlib.Path(sysconfig.get_config_var('LIBDIR'))/'libiomp5.so'
    if not lib.exists():lib=pathlib.Path(sys.prefix)/'lib/libiomp5.so'
    if not lib.exists():raise RuntimeError('intel-openmp libiomp5.so absent')
    tc=SRC/'vllm/libs/libtcmalloc_minimal.so.4'
    assert tc.exists()
    os.environ['LD_PRELOAD']=str(tc)+':'+str(lib)
    run('cpu-info',['lscpu'])
    run('memory-info',['cat','/proc/meminfo'])
    run('os-info',['cat','/etc/os-release'])
    run('runtime',[sys.executable,'-c','import pathlib,json,torch,vllm; assert pathlib.Path(vllm.__file__).resolve()==pathlib.Path.cwd()/"vllm/__init__.py"; from vllm.platforms import current_platform; print(json.dumps(dict(vllm=vllm.__version__,source=vllm.__file__,torch=torch.__version__,device=current_platform.device_type))); assert current_platform.device_type=="cpu"; assert not torch.cuda.is_available()'])
    os.environ['CHECK_NAME']='parser-baseline'
    env=os.environ.copy();env['CHECK_CONVERTER']=str(E/'baseline-converter.py')
    test='tests/utils_/test_argparse_utils.py'
    run('parser-baseline',[sys.executable,'-m','pytest','-p','pytest_converter','-p','pytest_reports',test,'-k','recipe_json_to_vllm_config_list_append','-v','-s','-p','no:cacheprovider'],expected=(1,),env=env)
    env['CHECK_NAME']='http-baseline'
    run('http-baseline',[sys.executable,'-m','pytest','-p','pytest_converter','-p','pytest_reports',test+'::test_recipe_json_to_vllm_config_serve_tokenize','-v','-s','-p','no:cacheprovider'],expected=(1,),env=env)
    assert '6 failed, 1 passed' in (E/'parser-baseline.log').read_text()
    assert 'custom_ops+' in (E/'http-baseline.log').read_text()
    (E/'baseline.yml').write_text('model: Qwen/Qwen3-0.6B\ncompilation-config:\n  custom_ops+: none\n')
    run('serve-cli-baseline',[sys.executable,'-m','vllm.entrypoints.cli.main','serve','--config',str(E/'baseline.yml')],expected=(2,))
    assert 'custom_ops+' in (E/'serve-cli-baseline.log').read_text()
    # Exit 1 alone is insufficient: the collector must confirm the expected
    # long-key/missing-value assertions, not an environment/collection failure.
    os.environ.update(CHECK_ROLE='candidate-http',CHECK_NAME='candidate-all')
    run('candidate-all',[sys.executable,'-m','pytest','-p','evidence_capture','-p','pytest_reports',test,'-v','-s','-p','no:cacheprovider'])
    os.environ['CHECK_ROLE']='normal-control'
    run('normal-control',[sys.executable,'-c',"import runpy,evidence_capture; evidence_capture.install(); runpy.run_path("+repr(str(ROOT/'normal_control.py'))+",run_name='__main__')"])
    diff=subprocess.check_output(['git','diff','--binary'],cwd=SRC)
    (E/'candidate.diff').write_bytes(diff)
    assert hashlib.sha256(diff).hexdigest()==PATCH_SHA
    save('source-identity.json',dict(head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=SRC,text=True).strip(),patch_sha256=digest(E/'candidate.diff'),source=str(SRC),wheel_commit=WHEEL_COMMIT))

if __name__=='__main__':
    stage=sys.argv[1]
    identity=dict(project='vllm',base=BASE,base_commit=BASE,patch_sha256=PATCH_SHA,github_repository=os.getenv('GITHUB_REPOSITORY'),github_sha=os.getenv('GITHUB_SHA'),github_run_id=os.getenv('GITHUB_RUN_ID'),github_run_attempt=os.getenv('GITHUB_RUN_ATTEMPT'),stage=stage,status='running',human_review=False)
    try:
        {'setup':setup,'checks':checks}[stage]()
        identity['status']='candidate_passed' if stage=='checks' else 'setup_completed'
    except BaseException as e:
        identity.update(status='failed',error=repr(e))
        if not (E/'failure.json').exists():save('failure.json',dict(stage=stage,failure_kind='unclassified_requires_log_review',error=repr(e)))
        raise
    finally:
        save(stage+'-result.json',identity)
        save('result.json',identity)
        save('environment.json',{k:os.getenv(k) for k in ('GITHUB_REPOSITORY','GITHUB_SHA','GITHUB_RUN_ID','GITHUB_RUN_ATTEMPT','ImageOS','ImageVersion')})
