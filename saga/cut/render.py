"""颯枷剪輯核心：剪輯表（EDL）→ 影片。每段可裁切推移、變速、調色、手持晃動；台詞跟著畫面走，可跨鏡延續。"""
import subprocess as sp
import numpy as np, cv2
W,H,FPS=1080,1920,24
def grade_lut(name):
    x=np.arange(256)/255.
    s=x*x*(3-2*x); c=.62*x+.38*s
    if name=='cold': r,g,b=c**1.10*.95, c**1.03*.985, .02+c**.95*.98
    elif name=='warm': r,g,b=.012+c**.97, c**1.03*.975, .018+c**1.10*.90
    else: r=g=b=c
    return np.clip(np.stack([b,g,r],1)*255,0,255).astype(np.uint8).reshape(1,256,3)
yy,xx=np.mgrid[0:H,0:W].astype(np.float32)
v=1-.42*np.clip((((xx/W-.5)/.72)**2+((yy/H-.5)/.72)**2)-.18,0,1)
VIG=cv2.merge([(v*255).astype(np.uint8)]*3); del yy,xx,v
rng=np.random.default_rng(7)
GR=[cv2.merge([cv2.GaussianBlur(np.clip(rng.normal(128,17,(H,W)),0,255).astype(np.uint8),(0,0),.8)]*3) for _ in range(5)]
def ease(t): return t*t*(3-2*t)
def frames(path):
    c=cv2.VideoCapture(path); f=c.get(cv2.CAP_PROP_FPS); o=[]
    while True:
        ok,i=c.read()
        if not ok: break
        o.append(i)
    return o,f
def render(edl,src,out,only=None):
    enc=None if only else sp.Popen(['ffmpeg','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s',f'{W}x{H}','-r',str(FPS),'-i','-','-c:v','libx264','-preset','veryfast','-crf','16','-pix_fmt','yuv420p',out],stdin=sp.PIPE)
    cache={}; n=0; t0=0.
    luts={k:grade_lut(k) for k in('cold','warm','none')}
    for si,s in enumerate(edl):
        a=round(t0*FPS); t0+=s['d']; N=round(t0*FPS)-a
        if s['src']!='black':
            if s['src'] not in cache: cache={s['src']:frames(src[s['src']])}
            fr,ff=cache[s['src']]
        for k in range(N):
            if only is not None and k!=N//2: n+=1; continue
            t=k/FPS
            if s['src']=='black': img=np.zeros((H,W,3),np.uint8)
            else:
                i=min(len(fr)-1,int((s.get('in',0)+t*s.get('sp',1))*ff+.001)); f=fr[i]; h,w=f.shape[:2]
                e=ease(k/max(1,N-1)) if s.get('ease') else k/max(1,N-1)
                c0=s.get('c',(.5,.5,1)); c1=s.get('c2',c0); cx,cy,z=[p+(q-p)*e for p,q in zip(c0,c1)]
                hh=s.get('hh',1.0); T=n/FPS
                dx=hh*(3.2*np.sin(T*1.9)+2.1*np.sin(T*3.7+1)); dy=hh*(2.8*np.sin(T*2.3+2)+1.7*np.sin(T*4.9))
                if s.get('hit') and t<.45:
                    q=s['hit']*np.exp(-t*9); dx+=q*np.sin(t*95); dy+=q*np.cos(t*80); z*=1+.0022*q
                z=max(z,1.015); sc=max(W/w,H/h)*z
                vw,vh=W/sc,H/sc; X=np.clip(cx*w,vw/2,w-vw/2)-vw/2; Y=np.clip(cy*h,vh/2,h-vh/2)-vh/2
                X=np.clip(X-dx/sc,0,w-vw);Y=np.clip(Y-dy/sc,0,h-vh)
                img=cv2.warpAffine(f,np.float32([[sc,0,-X*sc],[0,sc,-Y*sc]]),(W,H),flags=cv2.INTER_CUBIC)
                bl=cv2.GaussianBlur(cv2.resize(img,(W//4,H//4),interpolation=cv2.INTER_AREA),(0,0),1.0 if z>1.5 else .7)
                img=cv2.addWeighted(img,1.35,cv2.resize(bl,(W,H)),-.35,0)
                img=cv2.LUT(img,luts[s.get('g','none')]); img=cv2.multiply(img,VIG,scale=1/255)
                img=cv2.addWeighted(img,1,GR[n%5],.32,-41)
                if s.get('fi') and t<s['fi']: img=cv2.convertScaleAbs(img,alpha=t/s['fi'])
                if s.get('fl') and t<s['fl']: q=1-t/s['fl']; img=cv2.addWeighted(img,1,np.full_like(img,(190,225,255)),q*q*.85,0)
                fo=s.get('fo'); r=s['d']-t
                if fo and r<fo: img=cv2.convertScaleAbs(img,alpha=max(0,r/fo))
            if only is not None:
                cv2.imwrite(f'{only}/k{si:02d}.jpg',cv2.resize(img,(216,384),interpolation=cv2.INTER_AREA))
            else: enc.stdin.write(cv2.cvtColor(img,cv2.COLOR_BGR2RGB).tobytes())
            n+=1
    if enc: enc.stdin.close(); enc.wait()
    return t0
