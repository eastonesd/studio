import sys,numpy as np,subprocess as sp
sys.path.insert(0,'/home/claude/studio')
from saga.cut import sound as S
from scipy.io import wavfile
SR=48000;C=[66,58,46,64,98];T=np.cumsum([0]+C)/24;D=T[-1];n=int(D*SR);y=np.zeros((n+SR*5,2))
def add(x,t,g,I=S.ROOM,w=.3):
    x=S.rev(x,I,w);i=int(t*SR);x=x[:len(y)-i];y[i:i+len(x)]+=x*g
P=lambda t,m,g:add(S.piano(m,2.6,g),t,.55,S.HALL,.3)
# 前三段疑問（小調、停在半空），餅乾盒出現時轉大調、變輕快
for t,m,g in[(0,57,.6),(0,64,.4),(.7,72,.45),(1.4,71,.4)]:P(T[0]+t,m,g)
for t,m,g in[(0,53,.55),(0,60,.35),(.6,69,.4),(1.2,67,.38),(1.8,65,.36)]:P(T[1]+t,m,g)
for t,m,g in[(0,55,.5),(.5,62,.36),(1.0,65,.36)]:P(T[2]+t,m,g)
for k,(m)in enumerate([60,67,72,76,79,76]):P(T[3]+k*.42,m,.5 if k==0 else .42)
for k,(m)in enumerate([65,69,72,77]):P(T[4]+k*.42,m,.42)
for t,m,g in[(1.7,55,.45),(1.7,71,.4),(2.12,74,.4),(2.55,48,.55),(2.55,64,.4),(2.55,72,.5),(2.97,76,.35)]:P(T[4]+t,m,g)
add(S.clothes(.5),T[1]+.1,.5);add(S.clothes(.35),T[1]+1.1,.4);add(S.clothes(.4),T[3]+.3,.45)
rt=S.flt(S.nz(D+1),60,500)[:n];y[:n]+=rt[:,None]*.008
y=y[:n];f=int(.3*SR);y[-f:]*=np.linspace(1,0,f)[:,None];y=y/np.abs(y).max()*.8
wavfile.write('raw.wav',SR,(y*32767).astype(np.int16))
sp.run('ffmpeg -loglevel error -y -i raw.wav -af loudnorm=I=-16:TP=-1.5:LRA=9 -ar 48000 mix2.wav'.split(),check=True)
