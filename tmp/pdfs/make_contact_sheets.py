from pathlib import Path
import sys
from PIL import Image, ImageOps, ImageDraw

src=Path(sys.argv[1] if len(sys.argv)>1 else 'tmp/pdfs/textbook_render')
files=sorted(src.glob('page-*.png'))
out=Path(sys.argv[2] if len(sys.argv)>2 else 'tmp/pdfs/contact_sheets'); out.mkdir(parents=True,exist_ok=True)
thumb_w=260
for batch_start in range(0,len(files),12):
    batch=files[batch_start:batch_start+12]
    thumbs=[]
    for i,p in enumerate(batch,batch_start+1):
        im=Image.open(p).convert('RGB')
        h=round(im.height*thumb_w/im.width)
        im=im.resize((thumb_w,h))
        canvas=Image.new('RGB',(thumb_w+12,h+32),'white')
        canvas.paste(im,(6,24))
        ImageDraw.Draw(canvas).text((8,5),f'PDF page {i}',fill='black')
        thumbs.append(canvas)
    cell_w=max(x.width for x in thumbs); cell_h=max(x.height for x in thumbs)
    sheet=Image.new('RGB',(cell_w*4,cell_h*3),(225,229,232))
    for j,im in enumerate(thumbs): sheet.paste(im,((j%4)*cell_w,(j//4)*cell_h))
    sheet.save(out/f'sheet-{batch_start//12+1}.jpg',quality=88)
print(len(files),len(list(out.glob('*.jpg'))))
