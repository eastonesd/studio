"""颯枷剪輯核心：聲音。台詞跟著剪輯表走，音效、環境聲、配樂全部程式合成（沒有版權問題）。"""
import subprocess as sp
import numpy as np
from scipy.signal import butter,sosfilt,fftconvolve
SR=48000; rng=np.random.default_rng(3)
tm=lambda d:np.arange(int(d*SR))/SR
def flt(x,lo=None,hi=None,o=2):
    if lo and hi: s=butter(o,[lo,hi],'band',fs=SR,output='sos')
    elif lo: s=butter(o,lo,'high',fs=SR,output='sos')
    else: s=butter(o,hi,'low',fs=SR,output='sos')
    return sosfilt(s,x,axis=0)
nz=lambda d:rng.normal(0,1,int(d*SR))
def ir(d,hi): 
    n=int(d*SR);e=np.exp(-6*np.arange(n)/n)[:,None]; x=flt(rng.normal(0,1,(n,2))*e,None,hi); return x/np.sqrt((x**2).sum(0))
def rev(x,I,wet): 
    if x.ndim==1:x=np.stack([x,x],1)
    y=np.stack([fftconvolve(x[:,c],I[:,c]) for c in(0,1)],1); y*=wet; y[:len(x)]+=x; return y
HALL=ir(1.6,5000); ROOM=ir(.45,6000); BIG=ir(3.2,3500); OUT=ir(.35,3000)
def env(x,a,r):
    n=len(x);A=int(a*SR);Rr=int(r*SR);e=np.ones(n);e[:A]=np.linspace(0,1,A);e[n-Rr:]*=np.linspace(1,0,Rr)**1.5;return x*e
def boom(d=2.2,f0=62,f1=30):
    x=tm(d);f=f1+(f0-f1)*np.exp(-x*7);y=np.sin(2*np.pi*np.cumsum(f)/SR)*np.exp(-x*2.3); c=flt(nz(d),None,900)*np.exp(-x*22)*1.2; return np.tanh((y+c)*1.6)
def whoosh(d=.6,lo=300,hi=4500,pk=.7):
    x=tm(d);u=x/d;e=np.where(u<pk,(u/pk)**2.5,((1-u)/(1-pk))**1.5);return flt(nz(d),lo,hi)*e
def step(hard=1.):
    d=.22;x=tm(d);y=np.sin(2*np.pi*78*x)*np.exp(-x*42)*.9+flt(nz(d),900,5200)*np.exp(-x*95)*.55*hard+flt(nz(d),200,900)*np.exp(-x*45)*.4;return y*rng.uniform(.8,1.1)
def groan(d=2.6):
    x=tm(d);f=84+16*np.sin(x*2.1)+7*np.sin(x*7.7)+np.cumsum(rng.normal(0,.02,len(x)));p=2*np.pi*np.cumsum(f)/SR
    y=sum(np.sin(p*k*(1+.004*k*k))/k**.7 for k in(1,2.76,3.9,5.4,8.9)); y*=.6+.4*np.sign(np.sin(2*np.pi*np.cumsum(17+9*np.sin(x*3))/SR)); return env(flt(y+.6*flt(nz(d),500,3000),70,3800),.3,.8)*.3
def riser(d): x=tm(d);return flt(nz(d),500,7000)*(x/d)**3*.5+np.sin(2*np.pi*np.cumsum(110+330*(x/d)**2)/SR)*(x/d)**3*.25
def crack(): 
    y=np.zeros(int(.3*SR))
    for a in(0,.018,.03,.055): i=int(a*SR);z=flt(nz(.05),1200,7000)*np.exp(-tm(.05)*110);y[i:i+len(z)]+=z
    return y
def clothes(d=.35): x=tm(d);return flt(nz(d),500,3500)*np.sin(np.pi*x/d)**2*.5
def glass():
    d=1.1;x=tm(d);return sum(np.sin(2*np.pi*f*x)*np.exp(-x*q)*a for f,q,a in((2310,6,1),(4120,9,.5),(6480,13,.35),(3370,8,.3)))*.4
def door(): x=tm(.7);return np.tanh(2*(np.sin(2*np.pi*(55+60*np.exp(-x*30))*x)*np.exp(-x*11)+flt(nz(.7),150,1800)*np.exp(-x*20)*.8))
def gasp():
    d=.75;x=tm(d);y=sum(flt(nz(d),c*.8,c*1.25)*a for c,a in((700,1),(1250,.8),(2600,.5)));return y*np.sin(np.pi*(x/d)**.6)**2
B=60/92; m2f=lambda m:440*2**((m-69)/12)
def string(m,d,a=.5,r=.7,br=1100,vib=1):
    x=tm(d);f=m2f(m);y=np.zeros((len(x),2))
    for k,dt in enumerate((-.0035,-.0012,.0011,.0037)):
        ph=2*np.pi*f*(1+dt)*x+vib*.035*f/100*np.sin(2*np.pi*(5+.3*k)*x+k)*np.minimum(x/.8,1)+rng.uniform(0,6)
        z=sum(np.sin(h*ph)/h**1.15 for h in range(1,min(16,int(7000/f))+1));y[:,k%2]+=z;y[:,1-k%2]+=.4*z
    y=flt(y,None,br); 
    A=int(min(a,d*.45)*SR);Rr=int(min(r,d*.5)*SR);y[:A]*=np.linspace(0,1,A)[:,None];y[-Rr:]*=np.linspace(1,0,Rr)[:,None];return y*.1
def spic(m,g=1): x=tm(.24);return string(m,.24,.006,.15,2600,0)*np.exp(-x*9)[:,None]*2.2*g
def taiko(): x=tm(.9);return np.tanh(1.8*(np.sin(2*np.pi*np.cumsum(52+55*np.exp(-x*28))/SR)*np.exp(-x*6.5)+flt(nz(.9),200,1400)*np.exp(-x*40)*.5))
def piano(m,d=1.8,g=1): x=tm(d);f=m2f(m);return sum(np.sin(2*np.pi*f*h*(1+.0004*h*h)*x)*np.exp(-x*(1.7+h*.9))/h**1.3 for h in range(1,9))*g*.4*np.minimum(x/.003,1)

def SFX(k):
    """音效名 → (波形, 音量, 殘響量, 空間)"""
    t=tm(.35)
    return {'boom':lambda:(boom(3.),1.,.35,BIG),'thud':lambda:(boom(1.4,70,36),.45,.3,BIG),'riser':lambda:(riser(1.4),.3,.15,HALL),
    'whoosh':lambda:(whoosh(.5),.28,.15,HALL),'step':lambda:(step(1.1),.65,.25,HALL),'cloth':lambda:(clothes(),.4,.12,OUT),
    'crack':lambda:(crack(),.5,.1,ROOM),'glass':lambda:(glass(),.12,.2,HALL),'door':lambda:(door(),.6,.12,ROOM),
    'door_burst':lambda:(np.concatenate([(boom(2.6,85,32)+np.pad(door()*1.1,(0,int(2.6*SR)-int(.7*SR))))+np.pad(flt(nz(1.2),900,7000)*np.exp(-tm(1.2)*6)*.3,(0,int(2.6*SR)-int(1.2*SR)))]),1.,.38,BIG),
    'metal_groan':lambda:(groan(),.55,.35,BIG),'gasp':lambda:(gasp(),.5,.5,HALL),'applause':lambda:(clap(2.4),.2,.35,HALL),
    'heartbeat':lambda:(np.concatenate([taiko()[:int(.24*SR)],taiko()*.6]),.5,.15,BIG),
    'ding':lambda:(piano(88,2.2)+.6*np.pad(piano(95,2.08),(int(.12*SR),0))[:int(2.2*SR)],.55,.4,BIG),
    'alarm':lambda:(np.concatenate([np.tanh(3*np.sin(2*np.pi*880*tm(.14)))*.5,np.zeros(int(.09*SR))]*3),.22,.12,ROOM),
    'phone':lambda:(np.concatenate([np.sin(2*np.pi*1320*tm(.09))*.5,np.sin(2*np.pi*1760*tm(.12))*.5]),.3,.1,ROOM),
    'keys':lambda:(np.concatenate([flt(nz(.05),1500,6000)*np.exp(-tm(.05)*120) if i%3 else np.zeros(int(.07*SR)) for i in range(16)]),.35,.08,ROOM),
    'punch':lambda:(boom(.5,110,50)[:int(.4*SR)]+np.pad(flt(nz(.1),600,3500)*np.exp(-tm(.1)*50),(0,int(.4*SR)-int(.1*SR))),.8,.1,ROOM),
    'paper':lambda:(flt(nz(.35),2500,9000)*np.sin(np.pi*t/.35)**2*(.5+.5*np.sign(np.sin(t*160))),.3,.08,ROOM),
    'thunder':lambda:(flt(nz(3.),None,240)*np.exp(-tm(3.)*1.4)*3,.7,.4,BIG)}[k]()
SFX_NAMES=['boom','thud','riser','whoosh','step','cloth','crack','glass','door','door_burst','metal_groan','gasp','applause','heartbeat','ding','alarm','phone','keys','punch','paper','thunder']
def clap(d):
    y=np.zeros(int(d*SR))
    for _ in range(int(150*d)):
        z=flt(nz(.03),900,4200)*np.exp(-tm(.03)*150);i=rng.integers(0,len(y)-len(z));y[i:i+len(z)]+=z*rng.uniform(.3,1)
    return y*np.sin(np.pi*np.linspace(.12,1,len(y)))**.7
AMB_NAMES=['rain','car','street','room','office','crowd','crowd_far','none']
MUS_NAMES=['dread','march','party','party_far','standoff','build','sad','hope','wonder','tail','none']
def fade(x,a,b):
    n=len(x);A=min(n,int(a*SR));R=min(n,int(b*SR));x=x.copy()
    if A:x[:A]*=np.linspace(0,1,A)[:,None]
    if R:x[-R:]*=np.linspace(1,0,R)[:,None]
    return x
def ambience(k,d,src):
    n=lambda lo,hi:flt(rng.normal(0,1,(int(d*SR),2)),lo,hi)
    if k=='rain':return (n(1200,9000)*.05+n(None,320)*.22)*.55
    if k=='car':return (n(None,160)*.4+n(1500,6000)*.012)*.5
    if k=='street':return (n(None,420)*.2+n(400,1800)*.03)*.5
    if k in('room','office'):return (n(None,260)*.2+n(1500,6000)*.012)*.38
    y=np.zeros((int(d*SR),2))
    for _ in range(int(13*d)):
        l=int(rng.uniform(.5,1.3)*SR)
        if len(src)<=l+1 or len(y)<=l*1.3:break
        i=rng.integers(0,len(src)-l);z=src[i:i+l][::-1]*np.hanning(l);r=rng.uniform(.82,1.25);z=np.interp(np.arange(0,l-1,r),np.arange(l),z);j=rng.integers(0,len(y)-len(z));p=rng.uniform(.2,.8);y[j:j+len(z)]+=np.stack([z*p,z*(1-p)],1)
    return flt(rev(y,HALL,.7)[:len(y)],220,2300)*(.2 if k=='crowd' else .07)
def music(k,d):
    """一段配樂，長度 d 秒"""
    N=int(d*SR);out=np.zeros((N+SR*4,2))
    def M(x,at,g=1.,w=.3):
        x=rev(x,BIG,w)*g;i=int(max(0,at)*SR);m=min(len(x),len(out)-i)
        if m>0:out[i:i+m]+=x[:m]
    S=lambda m,dd,*a:string(m,max(.3,dd),*a)
    if k=='dread':
        for m in(33,45):M(S(m,d,min(1.5,d/3),.3,420),0,1.1)
        for q,m in((.75,57),(.55,60),(.3,59)):M(S(m,d*q,1.2,.2,900),d*(1-q),.55)
        for i,m in enumerate((69,72,71)):M(piano(m,2.4),.8+i*2*B,.28,.5)
    elif k in('march','build'):
        seq=(45,45,57,45,52,45,56,45) if k=='march' else (45,57,52,57,56,57,52,57);x=.0;n=0
        while x<d-.12:
            u=x/d;g=(.45+.4*u) if k=='march' else (.35+.65*u);M(spic(seq[n%8]+(0 if (n//16)%2==0 else -4),g),x,.7,.12)
            if n%8==0:M(taiko(),x,.35+.3*g)
            if k=='march' and n%8==6:M(taiko(),x,.2)
            x+=B/2;n+=1
        ch=((45,52,60),(41,48,57),(43,50,59),(40,47,56)) if k=='march' else ((45,52,60,69),(41,53,60,68),(40,52,59,68));L=d/len(ch)
        for i,c in enumerate(ch):
            for m in c:M(S(m,L+(.3 if i<len(ch)-1 else 0),.4,.3,850+(500*i if k=='build' else 0)),i*L,.42)
    elif k in('party','party_far'):
        W3=((48,(64,67,72)),(45,(64,69,72)),(41,(65,69,72)),(43,(65,67,71)));mel=(79,77,76,74,76,77,79,84,83,81,79,77);x=0.;n=0;gate=1 if k=='party' else .55
        while x<d-.05:
            c=W3[(n//3)%4]
            if n%3==0:M(piano(c[0],1.2),x,.36*gate,.25)
            else:
                for m in c[1]:M(piano(m,.7),x,.11*gate,.25)
            M(piano(mel[n%12],1.),x,.24*gate,.3);x+=.42;n+=1
        if k=='party_far':
            for m in(33,40):M(S(m,d,min(.8,d/3),.05,380),0,1.)
    elif k=='standoff':
        for m in(33,39.98,45):M(S(m,d,.05,.4,480),0,.9)
        for m in(81,82):M(S(m,d*.7,min(1.8,d/3),.4,3200,2),d*.3,.16)
        x=.2*d
        while x<d-.4:M(taiko(),x,.30,.15);M(taiko(),x+.24,.18,.15);x+=B*1.45
    elif k=='sad':
        ch=((45,57,60,64),(41,57,60,65),(48,55,60,64),(43,55,59,62));L=max(2.2,d/4);x=0;n=0
        while x<d:
            for m in ch[n%4]:M(S(m,min(L+.4,d-x+.2),.8,.6,900),x,.34)
            for i,m in enumerate(ch[n%4][1:]):M(piano(m+12,2.2),x+i*B*.75,.26,.5)
            x+=L;n+=1
    elif k in('hope','wonder'):
        ch=((41,57,60,65),(43,59,62,67),(45,60,64,69),(48,60,64,72));L=max(1.8,d/4);x=0;n=0
        while x<d:
            for m in ch[n%4]:M(S(m,min(L+.4,d-x+.2),.6,.5,1500),x,.38)
            for i in range(int(L/(B/2))):
                if x+i*B/2<d-.1:M(piano(ch[n%4][1+i%3]+(24 if k=='wonder' else 12),1.4),x+i*B/2,.2,.5)
            if k=='hope':M(taiko(),x,.4)
            x+=L;n+=1
    elif k=='tail':
        for m in(33,45,52):M(S(m,d,.02,min(2.1,d*.8),600),0,.9)
        M(piano(57,2.5),.9,.4,.6);M(piano(56,2.5),1.5,.35,.6)
    return out[:N]
def rms(x):return 20*np.log10(np.sqrt((x**2).mean())+1e-9)
def mixdown(edl,wavs,out):
    """edl：剪輯表；wavs：{台詞 id: wav 路徑}"""
    segs=edl['segs'];st={};t=0
    for s in segs: st[s['id']]=t;t+=s['d']
    TOT=t;N=int(TOT*SR)+SR;mix={k:np.zeros((N,2)) for k in('vo','mus','fx','amb')}
    def add(b,x,at,g=1.):
        if x.ndim==1:x=np.stack([x,x],1)*.85
        i=int(at*SR)
        if i<0:x=x[-i:];i=0
        m=min(len(x),N-i)
        if m>0:mix[b][i:i+m]+=x[:m]*g
    voc={}
    for n,p in wavs.items():
        r=sp.run(['ffmpeg','-loglevel','error','-i',str(p),'-af','highpass=f=75,acompressor=threshold=-20dB:ratio=3:attack=8:release=120','-ac','1','-ar',str(SR),'-f','f32le','-'],capture_output=True,check=True).stdout
        x=np.frombuffer(r,np.float32).astype(float);a=np.abs(x)>.02;voc[n]=x*(.11/np.sqrt((x[a]**2).mean())) if a.any() else x
    sc=sorted(edl.get('scenes',[]),key=lambda c:st[c['from']])
    scene=lambda T:next((c for c in reversed(sc) if st[c['from']]<=T+1e-3),{'amb':'room'})
    sp_of={'rain':(OUT,.12),'street':(OUT,.10),'car':(ROOM,.08),'office':(ROOM,.10),'room':(ROOM,.10),'none':(ROOM,.10),'crowd':(HALL,.20),'crowd_far':(HALL,.16)}
    prev=None
    for i,s in enumerate(segs):
        if not s.get('vo'):prev=None;continue
        n,a,dl=s['vo'][:3];l=min(s['d']-dl,len(voc[n])/SR-a)
        if l<=.02:prev=None;continue
        x=voc[n][int(a*SR):int((a+l)*SR)].copy();k=int(.006*SR)
        nx=segs[i+1].get('vo') if i+1<len(segs) else None
        goes=nx and nx[0]==n and abs(nx[1]-(a+l))<.02 and nx[2]==0 and dl+l>=s['d']-.02
        comes=prev and prev[0]==n and abs(prev[1]-a)<.02 and dl==0
        if goes and not s.get('muffle') and not segs[i+1].get('muffle'): # 連續台詞：接縫不淡出，直接多取一點交疊
            e=voc[n][int((a+l)*SR):int((a+l)*SR)+k];x=np.concatenate([x,e*np.linspace(1,0,len(e))])
        else:x[-k:]*=np.linspace(1,0,k)
        x[:k]*=np.linspace(0,1,k)
        I,w=sp_of.get(scene(st[s['id']]).get('amb'),(ROOM,.1))
        if s.get('muffle'):x=flt(x,None,1100)*1.1;I,w=HALL,.5
        add('vo',rev(x,I,w),st[s['id']]+dl);prev=(n,a+l)
    for c in edl.get('sfx',[]):
        if c['k'] not in SFX_NAMES or c['seg'] not in st:continue
        x,g,w,I=SFX(c['k']);add('fx',rev(x,I,w),st[c['seg']]+c.get('t',0),g*c.get('g',1))
    src=np.concatenate(list(voc.values())) if voc else np.zeros(SR)
    for i,c in enumerate(sc):
        a=st[c['from']];b=st[sc[i+1]['from']] if i+1<len(sc) else TOT
        if b-a<.05:continue
        if c.get('amb','none')!='none':
            y=ambience(c['amb'],b-a+.25,src);add('amb',fade(y,.15,.25),a)
        k=c.get('music','none')
        if k!='none':
            nxt=sc[i+1].get('music','none') if i+1<len(sc) else 'none';hard=nxt=='none'
            y=music(k,b-a+(0 if hard else .35));add('mus',fade(y,.02 if k in('standoff','tail') else .1,.04 if hard and k!='tail' else .35),a)
    v=np.abs(mix['vo']).max(1);k=int(.05*SR);v=np.convolve(v,np.ones(k)/k,'same')[::240];g=np.empty_like(v);e=0
    for i,u in enumerate(v):
        tg=min(1,u/.035);e+=(tg-e)*(.25 if tg>e else .012);g[i]=e
    g=np.interp(np.arange(N),np.arange(len(g))*240,g)[:,None]
    o=mix['vo']*2.2+mix['mus']*.30*(1-.5*g)+mix['fx']*.42*(1-.25*g)+mix['amb']*.9*(1-.3*g)
    o=np.tanh(o[:int(TOT*SR)]*1.1)/1.1
    sp.run(['ffmpeg','-loglevel','error','-y','-f','f32le','-ar',str(SR),'-ac','2','-i','-','-af','loudnorm=I=-15:TP=-1.5:LRA=11','-ar','48000',str(out)],input=o.astype(np.float32).tobytes(),check=True)
    return {k:round(float(rms(x)),1) for k,x in mix.items()}
