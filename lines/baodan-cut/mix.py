import sys,numpy as np,subprocess as sp
sys.path.insert(0,'/home/claude/studio')
from saga.cut import sound as S
from scipy.io import wavfile
SR=48000;D=249/24;n=int(D*SR);y=np.zeros((n+SR*4,2))
def add(x,t,g,I=S.ROOM,w=.3):
    x=S.rev(x,I,w);i=int(t*SR);x=x[:len(y)-i];y[i:i+len(x)]+=x*g
# 原創鋼琴：慢、留白
for t,m,g in[(.25,57,.55),(.25,64,.35),(1.15,72,.5),(1.8,71,.42),(2.55,53,.5),(2.55,60,.32),(3.55,69,.5),(4.3,67,.4),(5.0,48,.5),(5.0,55,.3),(5.95,64,.5),(6.7,67,.42),(7.45,52,.5),(7.45,59,.32),(8.35,68,.4),(9.05,64,.36)]:
    add(S.piano(m,3.2,g),t,.55,S.BIG,.45)
for t,m in[(0,45),(2.5,41),(5,48),(7.4,40)]: add(S.string(m,3.1,.9,1.2,600),t,.5,S.HALL,.3)
add(S.clothes(.5),.1,.35);add(S.clothes(.4),2.2,.3);add(S.clothes(.35),3.0,.22)
rt=S.flt(S.nz(D+1),60,500)[:n];y[:n]+=rt[:,None]*.012
y=y[:n];f=int(.6*SR);y[-f:]*=np.linspace(1,0,f)[:,None]
y=y/np.abs(y).max()*.8;wavfile.write('raw.wav',SR,(y*32767).astype(np.int16))
sp.run('ffmpeg -loglevel error -y -i raw.wav -af loudnorm=I=-16:TP=-1.5:LRA=9 -ar 48000 mix.wav'.split(),check=True)
