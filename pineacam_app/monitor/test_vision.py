from vision import sheet,infer
import json,io,base64
from PIL import Image,ImageDraw

def sample():
    lines=[json.dumps({'count':76,'id':'0123456789abcdef'}).encode()]
    for i in range(76):
        f=Image.new('RGB',(640,640),'#e5e6dd')
        d=ImageDraw.Draw(f)
        x=75+6*i
        d.ellipse((x-55,260,x+55,370),fill='#e62222')
        d.rectangle((255,500,395,600),fill='#124ca4')
        b=io.BytesIO()
        f.save(b,'JPEG')
        lines.append(str(-5000+i*200).encode()+b' '+base64.b64encode(b.getvalue()))
    return b'\n'.join(lines)
if __name__=='__main__':
    image,ts=sheet(sample())
    assert ts==[-4000,-1400,0,1200,4000,8400],ts
    print(ts,flush=True)
    print(infer(image))


