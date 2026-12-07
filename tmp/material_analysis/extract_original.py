from pathlib import Path
import zipfile, xml.etree.ElementTree as E, json, re, struct

root=Path('公司资料/转行全栈_解析源/后端基础预习资料')
out=Path('tmp/material_analysis/original_text'); out.mkdir(exist_ok=True)
ns={'p':'http://schemas.openxmlformats.org/presentationml/2006/main','a':'http://schemas.openxmlformats.org/drawingml/2006/main','r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
for file in list(root.glob('*.pptx'))+list(Path('tmp/material_analysis/converted_pptx').glob('*.pptx')):
    z=zipfile.ZipFile(file)
    rel={r.attrib['Id']:r.attrib['Target'] for r in E.fromstring(z.read('ppt/_rels/presentation.xml.rels'))}
    pages=[]
    for n,s in enumerate(E.fromstring(z.read('ppt/presentation.xml')).findall('p:sldIdLst/p:sldId',ns),1):
        target=rel[s.attrib['{'+ns['r']+'}id']]
        path=target.lstrip('/') if target.startswith('/') else 'ppt/'+target
        text='\n'.join(''.join(p.itertext()) if False else ''.join(t.text or '' for t in p.findall('.//a:t',ns)) for p in E.fromstring(z.read(path)).findall('.//a:p',ns))
        pages.append({'page':n,'text':text.strip(),'xml':path})
    (out/(file.stem+'.json')).write_text(json.dumps(pages,ensure_ascii=False,indent=2))
    (out/(file.stem+'.txt')).write_text('\n\n'.join(f"=== {p['page']} ===\n{p['text']}" for p in pages))
    print(file.name,len(pages))
