import json
from pathlib import Path
from playwright.sync_api import sync_playwright
R=Path(__file__).resolve().parents[3]; cred=json.loads((R/'.runtime/phase3-6-demo-credentials.json').read_text(encoding='utf-8')); out=R/'docs/product-completion-02c/evidence'; receipt={'responses':[],'console':[]}
with sync_playwright() as p:
 b=p.chromium.launch(headless=True);c=b.new_context(viewport={'width':1600,'height':1000},locale='zh-CN');page=c.new_page();page.on('console',lambda m:receipt['console'].append({'type':m.type,'text':m.text}) if m.type=='error' else None);page.on('response',lambda r:receipt['responses'].append({'status':r.status,'url':r.url}) if '/api/items/' in r.url else None)
 page.goto('http://127.0.0.1:5174/login',wait_until='domcontentloaded');page.get_by_test_id('auth-phone').fill(cred['username']);page.get_by_test_id('auth-password').fill(cred['password']);page.get_by_test_id('auth-submit').click();page.wait_for_timeout(1500)
 receipt['after_login_url']=page.url
 if '/onboarding' in page.url:
  skip=page.get_by_role('button',name='跳过');
  if skip.count(): skip.click();page.wait_for_timeout(1000)
 receipt['auth_storage']=page.evaluate("({token:!!localStorage.getItem('token'),user:!!localStorage.getItem('kaki_user')})")
 page.goto('http://127.0.0.1:5174/artifacts/155?version=2',wait_until='domcontentloaded',timeout=15000);page.wait_for_timeout(3000);receipt['artifact_url']=page.url;receipt['body']=page.locator('body').inner_text()[:1000];receipt['renderer_count']=page.locator('[data-testid="canonical-artifact-renderer"]').count();receipt['shell_count']=page.locator('[data-testid="artifact-shell"]').count();receipt['api']=page.evaluate("""async()=>{const t=localStorage.getItem('token');const r=await fetch('/api/items/155?version=2',{headers:{Authorization:`Bearer ${t}`}});return {status:r.status,body:await r.json()}}""");page.screenshot(path=str(out/'debug-artifact.png'),full_page=True);b.close()
(out/'root_cause_receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:receipt[k] for k in ('after_login_url','auth_storage','artifact_url','renderer_count','shell_count','responses')},ensure_ascii=False,indent=2))
