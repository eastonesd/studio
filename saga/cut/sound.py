import numpy as np, subprocess as sp
from scipy.signal import butter,sosfilt,fftconvolve
from s1_ep01 import EDL
SR=48000; rng=np.random.default_rng(3)
st={};t=0
for s in EDL: st[s['id']]=t; t+=s['d']
TOT=t; N=int(TOT*SR)+SR; mix={k:np.zeros((N,2)) for k in('vo','mus','fx','amb')}
tm=lambda d:np.arange(int(d*SR))/SR
def flt(x,lo=None,hi=None,o=2):
    if lo and hi: s=butter(o,[lo,hi],'band',fs=SR,output='sos')
    elif lo: s=butter(o,lo,'high',fs=SR,output='sos')
    else: s=butter(o,hi,'low',fs=SR,output='sos')
    return sosfilt(s,x,axis=0)
nz=lambda d:rng.normal(0,1,int(d*SR))
def add(b,x,at,g=1.,pan=0.):
    if x.ndim==1: x=np.stack([x*np.cos((pan+1)*np.pi/4),x*np.sin((pan+1)*np.pi/4)],1)*1.2
    i=int(at*SR); 
    if i<0: x=x[-i:]; i=0
    m=min(len(x),N-i); mix[b][i:i+m]+=x[:m]*g
def ir(d,hi): 
    n=int(d*SR);e=np.exp(-6*np.arange(n)/n)[:,None]; x=flt(rng.normal(0,1,(n,2))*e,None,hi); return x/np.sqrt((x**2).sum(0))
def rev(x,I,wet): 
    if x.ndim==1:x=np.stack([x,x],1)
    y=np.stack([fftconvolve(x[:,c],I[:,c]) for c in(0,1)],1); y*=wet; y[:len(x)]+=x; return y
HALL=ir(1.6,5000); ROOM=ir(.45,6000); BIG=ir(3.2,3500); OUT=ir(.35,3000)
def env(x,a,r):
    n=len(x);A=int(a*SR);Rr=int(r*SR);e=np.ones(n);e[:A]=np.linspace(0,1,A);e[n-Rr:]*=np.linspace(1,0,Rr)**1.5;return x*e
# ── 台詞 ──
voc={}
def load(n):
    if n not in voc:
        r=sp.run(['ffmpeg','-loglevel','error','-i',f'src/ep01-{n}.wav','-af','highpass=f=75,acompressor=threshold=-20dB:ratio=3:attack=8:release=120','-ac','1','-ar',str(SR),'-f','f32le','-'],capture_output=True).stdout
        x=np.frombuffer(r,np.float32).astype(float); a=np.abs(x)>.02; voc[n]=x*(.11/np.sqrt((x[a]**2).mean()))
    return voc[n]
space=lambda i:OUT if i in('A6','A8','A9','A10') else ROOM if i[0]in'ACH' else HALL
prev=None
for s in EDL:
    if 'vo' not in s: prev=None; continue
    n,a,dl,l=s['vo']; x=load(n)[int(a*SR):int((a+l)*SR)].copy()
    cont=prev and prev[0]==n and abs(prev[1]-a)<.02 and dl==0
    k=int(.006*SR); 
    if not cont: x[:k]*=np.linspace(0,1,k)
    x[-k:]*=np.linspace(1,.0 if True else 1,k)
    i=s['id']; w={'A1':.18,'A2':.18,'A3':.18,'A4':.18}.get(i,.12)
    if i=='B4': x=flt(x,None,1100)*1.1; w=.5
    if i in('B2','B3','B5','F1','F3'): w=.22
    add('vo',rev(x,space(i),w),st[i]+dl); prev=(n,a+l) if dl+l>=s['d']-.02 else None
# ── 音效 ──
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
fx=lambda x,at,g,w=.15,I=HALL,pan=0:add('fx',rev(x if x.ndim==2 else x,I,w),at,g)
fx(groan(),st['A1']+.1,.55,.35,BIG); fx(door(),st['A1']+.05,.3,.4,BIG)
fx(flt(nz(.7),2500,9000)*np.exp(-tm(.7)*5)*.4,st['A1']+.75,.22)
for a in(.08,.62):fx(step(.8),st['A2']+a,.6,.12,OUT)
fx(flt(nz(.35),700,4000)*np.exp(-tm(.35)*14),st['A2']+.09,.14,.1,OUT)
fx(riser(1.4),st['T']-1.4,.22); fx(boom(3.),st['T'],.95,.35,BIG); fx(door(),st['T'],.4,.4,BIG)
for k in range(9): fx(clothes(),st['A5']+.45+rng.uniform(0,.18),.2,.15,OUT)
fx(boom(1.4,70,36),st['A5']+.75,.45,.3,BIG)
fx(whoosh(.35),st['A10']-.15,.10)
fx(door(),st['A11']-.05,.6,.1,ROOM); fx(boom(1.5,55,32),st['A12'],.38,.2,BIG)
fx(riser(1.3),st['B1']-1.25,.3); fx(whoosh(.7),st['B1']-.45,.3)
for a in(.02,.5): fx(step(1.2),st['B4']+a+.05,.8,.3)
fx(glass(),st['B5']+.1,.12); fx(glass(),st['C2']+2.35,.07)
fx(whoosh(.3),st['D1']+.05,.25);fx(clothes(),st['D1']+.3,.45);fx(whoosh(.25),st['D1']+.75,.2)
fx(crack(),st['D2']+.35,.5,.1,ROOM);fx(door(),st['D3']+.02,.35,.15,ROOM)
for a in(.15,.62,1.08):fx(step(1.2),st['D3']+a,.7,.25)
fx(door(),st['E1'],1.1,.4,BIG);fx(boom(2.6,85,32),st['E1'],1.,.35,BIG);fx(flt(nz(1.2),900,7000)*np.exp(-tm(1.2)*6),st['E1'],.3,.4,BIG);fx(door(),st['E2']-.02,.7,.4,BIG)
for a in(.2,.7):fx(step(1.2),st['F2']+a,.65,.35)
for a in(.1,.6,1.1):fx(step(1.2),st['G1']+a,.6,.35)
for a in(.35,.85,1.35):fx(step(1.1),st['G3']+a,.35,.35)
fx(boom(1.6,60,32),st['H2'],.5,.3,BIG);fx(riser(2.2),st['END']-2.2,.3);fx(boom(3.2,75,28),st['END'],1.1,.4,BIG);fx(door(),st['END'],.5,.4,BIG)
# ── 環境聲 ──
def bed(a,b,x,g,fi=.3,fo=.3): add('amb',env(x[:int((b-a)*SR)],fi,fo) if x.ndim==1 else x,a,g)
d=st['A11']; bed(0,st['T']+.1,flt(nz(d),1200,9000)*.05+flt(nz(d),None,320)*.22,.55,.6,.1)
bed(st['A5'],st['A11'],flt(nz(12),1200,9000)*.05+flt(nz(12),None,320)*.22,.55,.1,.1)
bed(st['A11'],st['B1'],flt(nz(6),None,160)*.4+flt(nz(6),1500,6000)*.012,.5,.1,.3)
# 人群：用自家配音切碎疊成聽不清內容的低語
src=np.concatenate([load(n) for n in('s01-l1','s04-l2','s06-l1','s07-l1','s10-l1','s11-l1','s12-l1')])
def crowd(d,k=26):
    y=np.zeros((int(d*SR),2))
    for _ in range(int(k*d/2)):
        l=int(rng.uniform(.5,1.3)*SR);i=rng.integers(0,len(src)-l);z=src[i:i+l][::-1]*np.hanning(l);r=rng.uniform(.82,1.25);z=np.interp(np.arange(0,l-1,r),np.arange(l),z);j=rng.integers(0,max(1,len(y)-len(z)));z=z[:len(y)-j];p=rng.uniform(.2,.8);y[j:j+len(z)]+=np.stack([z*p,z*(1-p)],1)
    return flt(rev(y,HALL,.7)[:len(y)],220,2300)
def crowdbed(a,b,g):
    x=crowd(b-a);n=len(x);f=int(.25*SR);x[:f]*=np.linspace(0,1,f)[:,None];x[-f:]*=np.linspace(1,0,f)[:,None];add('amb',x,a,g)
crowdbed(st['B1']-.4,st['D1'],.20);crowdbed(st['D1'],st['Z'],.07)
def clap(d):
    y=np.zeros((int(d*SR),2))
    for _ in range(int(150*d)):
        z=flt(nz(.03),900,4200)*np.exp(-tm(.03)*150);i=rng.integers(0,len(y)-len(z));p=rng.uniform(.2,.8);y[i:i+len(z)]+=np.stack([z*p,z*(1-p)],1)*rng.uniform(.3,1)
    return y*np.sin(np.pi*np.linspace(.12,1,len(y)))[:,None]**.7
add('amb',rev(clap(2.4),HALL,.35),st['B5']+.15,.09)
def gasp():
    d=.75;x=tm(d);y=sum(flt(nz(d),c*.8,c*1.25)*a for c,a in((700,1),(1250,.8),(2600,.5)));return y*np.sin(np.pi*(x/d)**.6)**2
add('amb',rev(gasp(),HALL,.5),st['E2']+.05,.22);crowdbed(st['E3'],st['F2'],.13)
bed(st['E1']+.3,TOT-2.4,flt(nz(TOT),None,260)*.2+flt(nz(TOT),1500,6000)*.012,.35,.3,.2)
# ── 配樂（自製，A 小調，92 BPM）──
B=60/92; m2f=lambda m:440*2**((m-69)/12)
def string(m,d,a=.5,r=.7,br=1100,vib=1):
    x=tm(d);f=m2f(m);y=np.zeros((len(x),2))
    for k,dt in enumerate((-.0035,-.0012,.0011,.0037)):
        ph=2*np.pi*f*(1+dt)*x+vib*.035*f/100*np.sin(2*np.pi*(5+.3*k)*x+k)*np.minimum(x/.8,1)+rng.uniform(0,6)
        z=sum(np.sin(h*ph)/h**1.15 for h in range(1,min(16,int(7000/f))+1));y[:,k%2]+=z;y[:,1-k%2]+=.4*z
    y=flt(y,None,br); 
    A=int(a*SR);Rr=int(min(r,d*.6)*SR);y[:A]*=np.linspace(0,1,A)[:,None];y[-Rr:]*=np.linspace(1,0,Rr)[:,None];return y*.1
def spic(m,g=1): x=tm(.24);return string(m,.24,.006,.15,2600,0)*np.exp(-x*9)[:,None]*2.2*g
def taiko(): x=tm(.9);return np.tanh(1.8*(np.sin(2*np.pi*np.cumsum(52+55*np.exp(-x*28))/SR)*np.exp(-x*6.5)+flt(nz(.9),200,1400)*np.exp(-x*40)*.5))
def piano(m,d=1.8,g=1): x=tm(d);f=m2f(m);return sum(np.sin(2*np.pi*f*h*(1+.0004*h*h)*x)*np.exp(-x*(1.7+h*.9))/h**1.3 for h in range(1,9))*g*.4*np.minimum(x/.003,1)
M=lambda x,at,g=1.,w=.3:add('mus',rev(x,BIG,w),at,g)
T=st['T']
for m in(33,45):M(string(m,T+.3,1.5,.2,420),0,1.1)
for m,a in((57,1.6),(60,3.1),(59,4.7)):M(string(m,T-a+.05,1.2,.15,900),a,.55)
for i,m in enumerate((69,72,71)):M(piano(m,2.4),1.0+i*2*B,.28,.5)
a=st['A5'];e=st['B1']
seq=(45,45,57,45,52,45,56,45)
k=0;x=a+.75
while x<e-.2:
    g=.45+.4*(x-a)/(e-a);M(spic(seq[k%8]+(0 if (k//16)%2==0 else -4),g),x,.75,.12)
    if k%8==0:M(taiko(),x,.42+.2*g)
    if k%8==6:M(taiko(),x,.2)
    x+=B/2;k+=1
ch=((45,52,60),(41,48,57),(43,50,59),(40,47,56))
L=(e-a-.75)/4
for i,c in enumerate(ch):
    for m in c:M(string(m,L+.35,.35,.4,850),a+.75+i*L,.42)
# 宴會：小圓舞曲鋼琴（從大廳傳出來，被踹門切斷）
q=.42;x=st['B1'];k=0;W3=((48,(64,67,72),76),(45,(64,69,72),74),(41,(65,69,72),72),(43,(65,67,71),74))
mel=(79,77,76,74,76,77,79,84,83,81,79,77)
while x<st['Z']:
    c=W3[(k//3)%4];gate=.55 if x>=st['D1'] else 1
    if k%3==0:M(piano(c[0],1.2),x,.36*gate,.25)
    else:
        for m in c[1]:M(piano(m,.7),x,.11*gate,.25)
    M(piano(mel[k%12],1.),x,.24*gate,.3);x+=q;k+=1
for m in(33,40):M(string(m,st['Z']-st['D1'],.8,.05,380),st['D1'],1.0)
a0=int(st['Z']*SR);f=int(.03*SR);mix['mus'][a0:a0+f]*=np.linspace(1,0,f)[:,None];mix['mus'][a0+f:]=0;mix['amb'][a0+f:int(st['E1']*SR)]=0
# 對峙
a=st['E1'];e=st['END']
for m in(33,39.98,45):M(string(m,st['G1']-a,.05,.4,480),a,.9)
for m in(81,82):M(string(m,st['G1']-st['F1']+.3,1.8,.4,3200,2),st['F1'],.16)
x=st['F1']
while x<st['H1']-.1:M(taiko(),x,.30,.15);M(taiko(),x+.24,.18,.15);x+=B*1.45
x=st['G1'];k=0
while x<e-.1:
    g=.35+.65*(x-st['G1'])/(e-st['G1']);M(spic((45,57,52,57,56,57,52,57)[k%8],g),x,.6,.12);
    if k%8==0:M(taiko(),x,.35+.35*g)
    x+=B/2;k+=1
L=(e-st['G1'])/3
for i,c in enumerate(((45,52,60,69),(41,53,60,68),(40,52,59,68))):
    for m in c:M(string(m,L+(.3 if i<2 else 0),.5,.3 if i<2 else .04,900+500*i),st['G1']+i*L,.4+.08*i)
j=int(e*SR);tail=np.linspace(1,0,int(.25*SR))[:,None];mix['mus'][j:j+len(tail)]*=tail;mix['mus'][j+len(tail):]=0
for m in(33,45,52):M(string(m,2.5,.02,2.1,600),e,.9)
M(piano(57,2.5),e+.9,.4,.6);M(piano(56,2.5),e+1.5,.35,.6)
# ── 混音：配樂在說話時讓路 ──
v=np.abs(mix['vo']).max(1);k=int(.05*SR);v=np.convolve(v,np.ones(k)/k,'same')[::240];g=np.empty_like(v);s=0
for i,u in enumerate(v): 
    tgt=min(1,u/.035);s+=(tgt-s)*(.25 if tgt>s else .012);g[i]=s
g=np.interp(np.arange(N),np.arange(len(g))*240,g)[:,None]
rms=lambda x:20*np.log10(np.sqrt((x**2).mean())+1e-9)
print({k:round(rms(x),1) for k,x in mix.items()})
o=mix['vo']*2.2+mix['mus']*.30*(1-.5*g)+mix['fx']*.42*(1-.25*g)+mix['amb']*.9*(1-.3*g)
o=o[:int(TOT*SR)];o=np.tanh(o*1.1)/1.1
sp.run(['ffmpeg','-loglevel','error','-y','-f','f32le','-ar',str(SR),'-ac','2','-i','-','-af','loudnorm=I=-15:TP=-1.5:LRA=11','-ar','48000','w/mix.wav'],input=o.astype(np.float32).tobytes(),check=True)
for k,x in mix.items(): sp.run(['ffmpeg','-loglevel','error','-y','-f','f32le','-ar',str(SR),'-ac','2','-i','-',f'w/st-{k}.wav'],input=(x*.5).astype(np.float32).tobytes())
sec=lambda x:[round(rms(x[i*SR*2:(i+1)*SR*2])) for i in range(int(TOT/2))]
print('vo ',sec(mix['vo']*2.2));print('mus',sec(mix['mus']*.30));print('fx ',sec(mix['fx']*.42));print('amb',sec(mix['amb']*.9))
