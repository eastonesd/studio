import sys,cv2,numpy as np,subprocess as sp
from PIL import Image,ImageDraw,ImageFont,ImageFilter
sys.path.insert(0,'/home/claude/studio')
W,H,F=1080,1920,24
CUT=[('a',0,43),('b',10,58),('d',0,38),('c',4,48),('e',2,76)]
def layer(items):
    im=Image.new('L',(W,H),0);d=ImageDraw.Draw(im)
    for t,y,s in items: d.text((W//2,y),t,font=ImageFont.truetype('wk.ttf',s),fill=255,anchor='mm')
    sh=im.filter(ImageFilter.GaussianBlur(16)); sh=np.minimum(np.asarray(sh).astype(np.float32)*1.5,255)*.62
    return np.asarray(im).astype(np.float32)/255, sh/255
T=layer([('爸媽的保單',1350,78),('你知道放在哪嗎？',1458,78)]); M=layer([('東石',1556,46)])
y0,y1=1220,1650
WHITE=np.array([232,242,246],np.float32); GOLD=np.array([124,190,226],np.float32)
def put(f,l,col,k):
    r=f[y0:y1].astype(np.float32); a,s=l[0][y0:y1,:,None]*k,l[1][y0:y1,:,None]*k
    f[y0:y1]=np.clip(r*(1-s)*(1-a)+col*a,0,255).astype(np.uint8)
N=sum(b-a for _,a,b in CUT); print(N/F)
p=sp.Popen(f'ffmpeg -loglevel error -y -f rawvideo -pix_fmt bgr24 -s {W}x{H} -r {F} -i - -i mix.wav -c:v libx264 -crf 17 -preset medium -pix_fmt yuv420p -color_primaries bt709 -color_trc bt709 -colorspace bt709 -c:a aac -b:a 192k -shortest -movflags +faststart out.mp4'.split(),stdin=sp.PIPE) if len(sys.argv)<2 else None
rng=np.random.default_rng(1);G=[cv2.resize(rng.normal(0,3.2,(H//2,W//2)).astype(np.float32),(W,H)) for _ in range(4)]
G=[(np.clip(g,0,20).astype(np.uint8),np.clip(-g,0,20).astype(np.uint8)) for g in G]
n=0;t_e=N-(CUT[-1][2]-CUT[-1][1])
if p:
  for i,a,b in CUT:
    c=cv2.VideoCapture(i+'.mp4');k=0
    while k<b:
        ok,f=c.read(); assert ok
        if k>=a:
            f=cv2.resize(f,(W,1964),interpolation=cv2.INTER_LANCZOS4)[22:22+H].copy()
            g=G[n%4]; f=cv2.subtract(cv2.add(f,cv2.merge([g[0]]*3)),cv2.merge([g[1]]*3))
            put(f,T,WHITE,min(1,(n+6)/12))
            if n>=t_e+14: put(f,M,GOLD,min(1,(n-t_e-14)/14))
            if n>N-9: f=cv2.convertScaleAbs(f,alpha=(N-n)/9)
            p.stdin.write(f.tobytes()); n+=1
        k+=1
  p.stdin.close();p.wait()
