import cv2,numpy as np,subprocess as sp
from PIL import Image,ImageDraw,ImageFont,ImageFilter
W,H,F=1080,1920,24
CUT=[('e',2,68,['爸爸突然住院了']),('a',0,58,['要辦理賠','保單卻找不到']),('d',0,46,['翻了半天','只找到老花眼鏡']),('b',6,70,['原來媽媽收在餅乾盒裡']),('c2',0,98,['今晚就問爸媽一句','「保單放在哪？」'])]
def layer(items):
    im=Image.new('L',(W,H),0);d=ImageDraw.Draw(im)
    for t,y,s in items: d.text((W//2,y),t,font=ImageFont.truetype('wk.ttf',s),fill=255,anchor='mm',stroke_width=1)
    sh=np.minimum(np.asarray(im.filter(ImageFilter.GaussianBlur(18))).astype(np.float32)*1.9,255)*.72
    return np.asarray(im).astype(np.float32)/255,sh/255
def two(t): return layer([(x,1390+(k-(len(t)-1)/2)*112,84) for k,x in enumerate(t)])
L=[two(c[3]) for c in CUT]; M=layer([('東石　看不懂的保單，我們幫你看',1566,44)])
y0,y1=1220,1650
WHITE=np.array([232,242,246],np.float32);GOLD=np.array([130,200,236],np.float32)
def put(f,l,col,k):
    r=f[y0:y1].astype(np.float32);a,s=l[0][y0:y1,:,None]*k,l[1][y0:y1,:,None]*k
    f[y0:y1]=np.clip(r*(1-s)*(1-a)+col*a,0,255).astype(np.uint8)
x=np.arange(256)/255.; lift=x**.74                       # 提亮、偏暖，不要陰森
LUT=np.clip(np.stack([lift*.95,lift*1.0,lift*1.05],1)*255,0,255).astype(np.uint8).reshape(1,256,3)
N=sum(c[2]-c[1] for c in CUT);print(N/F)
p=sp.Popen(f'ffmpeg -loglevel error -y -f rawvideo -pix_fmt bgr24 -s {W}x{H} -r {F} -i - -i mix2.wav -c:v libx264 -crf 18 -preset medium -pix_fmt yuv420p -color_primaries bt709 -color_trc bt709 -colorspace bt709 -c:a aac -b:a 192k -shortest -movflags +faststart out.mp4'.split(),stdin=sp.PIPE)
n=0
for (i,a,b,_),l in zip(CUT,L):
    c=cv2.VideoCapture(i+'.mp4')
    for k in range(b):
        ok,f=c.read(); assert ok,(i,k)
        if k<a: continue
        f=cv2.LUT(cv2.resize(f,(W,1964),interpolation=cv2.INTER_LANCZOS4)[22:22+H],LUT).copy()
        put(f,l,WHITE,min(1,(k-a+3)/7) if n>8 else 1)
        if i=='c2' and k>38: put(f,M,GOLD,min(1,(k-38)/10))
        p.stdin.write(f.tobytes());n+=1
p.stdin.close();p.wait()
