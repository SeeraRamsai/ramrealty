from pathlib import Path
from html.parser import HTMLParser
from datetime import date
from urllib.parse import urlsplit,unquote
import json,re,xml.etree.ElementTree as ET,tomllib
root=Path('dist'); errors=[];checks=0
class Page(HTMLParser):
 def __init__(self,s):super().__init__();self.tags=[];self.feed(s)
 def handle_starttag(self,t,a):self.tags.append((t,dict(a)))
for p in root.rglob('*.html'):
 s=p.read_text(encoding='utf-8');page=Page(s); ids=[a['id'] for t,a in page.tags if 'id' in a]
 def check(ok,msg):
  global checks
  checks+=1
  if not ok:errors.append(f'{p}: {msg}')
 check(sum(t=='h1' for t,a in page.tags)==1,'one H1')
 check(sum(t=='main' for t,a in page.tags)==1,'one main')
 check('main-content' in ids,'skip target')
 check(len(ids)==len(set(ids)),'unique IDs')
 for t,a in page.tags:
  if t=='img':check('alt' in a,'image alt')
  for responsive_attr in ('srcset','imagesrcset'):
   if responsive_attr not in a:continue
   descriptors=[]
   for candidate in a.get(responsive_attr,'').split(','):
    parts=candidate.strip().split()
    if not parts:continue
    v=urlsplit(parts[0]);f=root/unquote(v.path.lstrip('/')) if v.path.startswith('/') else p.parent/unquote(v.path)
    check(f.exists(),f'missing responsive asset {parts[0]}')
    if len(parts)>1:descriptors.append(parts[1])
   check(len(descriptors)==len(set(descriptors)),f'duplicate {responsive_attr} descriptors')
  for key in ('href','src','data-src','data-original-src','data-inline-stylesheet'):
   u=a.get(key,'');v=urlsplit(u)
   if v.scheme or v.netloc or not u:continue
   if v.path:
    f=root/unquote(v.path.lstrip('/')) if v.path.startswith('/') else p.parent/unquote(v.path)
    if f.is_dir():f=f/'index.html'
    check(f.exists(),f'missing asset {u}')
   if v.fragment:
    target_ids=ids
    if v.path and f.exists() and f.suffix=='.html':
     target_ids=[a['id'] for t,a in Page(f.read_text(encoding='utf-8')).tags if 'id' in a]
    if not v.path or (f.exists() and f.suffix=='.html'):
     check(unquote(v.fragment) in target_ids,f'missing fragment {u}')
 for raw in re.findall(r'<script type="application/ld\+json">(.*?)</script>',s,re.S):
  schema=json.loads(raw);checks+=1
  if isinstance(schema,dict) and schema.get('@type')=='RealEstateListing':
   check('address' not in schema and 'broker' not in schema,'listing uses supported WebPage properties')
   check(schema.get('about',{}).get('@type')=='ApartmentComplex','listing describes the apartment project')
   check(schema.get('publisher',{}).get('telephone')=='+91-93918-49464','listing publisher contact')
   check(schema.get('breadcrumb',{}).get('@type')=='BreadcrumbList','listing breadcrumb data')
 form_names={a.get('value') for t,a in page.tags if t=='input' and a.get('name')=='form-name'}
 if form_names:
  if p == root/'site-visit'/'index.html':
   check(form_names=={'site-visit-booking','site-visit-notification'},'site-visit form registrations')
  else:
   check(len(form_names)==1,'one Netlify form name per page')
  if 'property-enquiry' in form_names or 'site-visit-booking' in form_names:
   check('name="bot-field"' in s,'honeypot')
  if 'property-enquiry' in form_names:
   check('name="contact_consent"' in s,'enquiry consent field')
  if 'site-visit-booking' in form_names:
   check('name="whatsapp_updates_consent"' in s,'site-visit WhatsApp consent field')
  if 'site-visit-notification' in form_names:
   check('data-netlify="true" hidden' in s and
         all(f'name="{field}"' in s for field in ('booking_reference','property','visit_date','visit_time')),
         'site-visit notification registration fields')
  if not form_names.issubset({'property-enquiry','site-visit-booking','site-visit-notification'}):
   check(False,'recognized Netlify form name')
# Shared Netlify form names must register the same union of fields on every page.
field_sets=[]
for page_path in root.rglob('*.html'):
 parsed=Page(page_path.read_text(encoding='utf-8'))
 if any(t=='form' and a.get('name')=='property-enquiry' for t,a in parsed.tags):
  field_sets.append((page_path,{a['name'] for t,a in parsed.tags if t in ('input','select','textarea') and a.get('name')}))
expected_fields=set().union(*(names for _,names in field_sets))
for page_path,names in field_sets:
 checks+=1
 if names!=expected_fields:errors.append(f'{page_path}: shared Netlify schema missing {sorted(expected_fields-names)}')
sitemap=ET.parse(root/'sitemap.xml');config=tomllib.loads(Path('netlify.toml').read_text());checks+=2
header_rules={rule.get('for'):rule.get('values',{}) for rule in config.get('headers',[])}
global_headers=header_rules.get('/*',{})
checks+=3
if global_headers.get('X-Content-Type-Options')!='nosniff':errors.append('netlify.toml: nosniff header missing')
if "object-src 'none'" not in global_headers.get('Content-Security-Policy','') or "form-action 'self'" not in global_headers.get('Content-Security-Policy',''):errors.append('netlify.toml: security policy missing')
if header_rules.get('/assets/*',{}).get('Cache-Control')!='public, max-age=86400, must-revalidate':errors.append('netlify.toml: static asset caching header missing')
# Canonical destinations must exist, be indexable and agree with the sitemap.
titles=[]
for loc in sitemap.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}loc'):
 u=loc.text;target=root/urlsplit(u).path.lstrip('/')
 if target.is_dir():target=target/'index.html'
 check(target.exists(),f'sitemap target missing {u}')
 if not target.exists():continue
 parsed=Page(target.read_text(encoding='utf-8'))
 check(any(t=='link' and a.get('rel')=='canonical' and a.get('href')==u for t,a in parsed.tags),f'sitemap/canonical mismatch {u}')
 check(not any(t=='meta' and a.get('name','').lower()=='robots' and 'noindex' in a.get('content','').lower() for t,a in parsed.tags),f'sitemap target noindex {u}')
 title=re.search(r'<title>(.*?)</title>',target.read_text(encoding='utf-8'),re.S)
 check(bool(title and title.group(1).strip()),f'missing title {u}')
 if title:titles.append(title.group(1))
for entry in sitemap.getroot():
 lastmod=entry.find('{http://www.sitemaps.org/schemas/sitemap/0.9}lastmod')
 try:
  modified=date.fromisoformat(lastmod.text if lastmod is not None else '')
  check(modified<=date.today(),'future sitemap lastmod')
 except (ValueError,TypeError):check(False,'missing or invalid sitemap lastmod date')
check(len(titles)==len(set(titles)),'duplicate sitemap page titles')
redirects={r['from']:r['to'] for r in config.get('redirects',[])}
friendly_pages={
 '/about/':('/about.html',),
 '/faq/':('/faq.html',),
 '/privacy/':('/privacy.html',),
 '/site-visit/':('/site-visit.html',),
}
sitemap_urls={node.text for node in sitemap.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}loc')}
for canonical,aliases in friendly_pages.items():
 check('https://ramrealty.in'+canonical in sitemap_urls,f'friendly URL missing from sitemap: {canonical}')
 check(canonical not in redirects,f'canonical URL must not redirect to itself: {canonical}')
 for alias in aliases:check(redirects.get(alias)==canonical,f'legacy URL must redirect to {canonical}: {alias}')
runtime_redirects={}
for line in (root/'_redirects').read_text(encoding='utf-8').splitlines():
 line=line.strip()
 if not line or line.startswith('#'):continue
 parts=line.split()
 check(len(parts)==3,f'invalid runtime redirect {line}')
 if len(parts)!=3:continue
 start,target,status=parts
 check(status=='301!',f'canonical redirect must be forced and permanent: {start}')
 check(start not in runtime_redirects,f'duplicate runtime redirect {start}')
 runtime_redirects[start]=target
check(runtime_redirects==redirects,'publish-directory redirects differ from netlify.toml')
check(not any('*' in start for start in runtime_redirects),'no catch-all rewrite hiding missing pages')
for start,target in redirects.items():
 seen=set();current=start
 while current in redirects and current not in seen:seen.add(current);current=redirects[current]
 check(current not in seen,f'redirect loop {start}')
 if not urlsplit(target).scheme:
  f=root/target.lstrip('/')
  if f.is_dir():f=f/'index.html'
  check(f.exists(),f'redirect target missing {target}')
print(json.dumps({'checks':checks,'errors':errors},indent=2))
raise SystemExit(bool(errors))
