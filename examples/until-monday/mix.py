import numpy as np
import wave, json, subprocess
R=48000; F=2000; N=R*10
T=np.arange(N)/R
cues={'fps':24,'frames':240,'sample_rate':R,'notes':'Frame numbers are inclusive and start at 1. Mouth cues are approximate visual accents, not phoneme alignment. Use the separate voice stems for jaw amplitude.','lines':[]}
rng=np.random.default_rng(418)
signals={name:np.zeros(N) for name in ['mira','rowan']}
def save(file,x):
    with wave.open(file,'wb') as w:
        w.setparams((1 if x.ndim==1 else x.shape[1],2,R,0,'NONE','NONE'))
        w.writeframes(np.rint(32767*np.clip(x,-1,1)).astype('<i2').tobytes())
    print(file,round(20*np.log10(np.max(np.abs(x))),1),round(10*np.log10((x*x).mean()),1))
def line(file,first,last,words,mouth):
    speaker=file[:-1]
    male=speaker=='rowan'
    dur=(last-first+1)*F
    raw=['ffmpeg','-v','error','-nostdin','-i',file+'.aiff','-ac','1','-ar','48000','-f','f32le','pipe:1']
    n=len(subprocess.check_output(raw))//4
    ratio=.956 if male else .971
    speed=n/(dur*ratio)
    vf=f'aresample=48000,asetrate={int(R*ratio)},aresample=48000,atempo={speed:.7f},highpass=f=75,lowpass=f=9650,equalizer=f=4200:width_type=o:width=1:g=-1.4'
    y=np.frombuffer(subprocess.check_output(raw[:6]+['-af',vf]+raw[6:]),'<f4').astype(float)
    y=np.interp(np.linspace(0,len(y)-1,dur),np.arange(len(y)),y)
    y*=.154/np.std(y)
    y=.91*np.tanh(y/.91)
    y[:96]*=np.linspace(0,1,96)
    y[-192:]*=np.linspace(1,0,192)
    signals[speaker][(first-1)*F:last*F]=y
    print(file,first,last,'rms',' '.join(f'{first+i}:{int(v)}' for i,v in enumerate(100*np.std(y.reshape(-1,F),axis=1))))
    cues['lines'].append(dict(speaker=speaker,voice='Daniel' if male else 'Samantha',start=first,end=last,text=words,mouth=mouth))
line('mira1',17,44,'You missed your train.',[[17,'U'],[20,'M'],[22,'E'],[28,'U'],[32,'REST'],[37,'E'],[44,'REST']])
line('rowan1',67,84,'I know.',[[68,'A'],[71,'E'],[74,'REST'],[77,'O'],[81,'U'],[84,'REST']])
line('mira2',101,149,"There isn't another one till Monday.",[[101,'E'],[106,'E'],[109,'REST'],[113,'A'],[117,'E'],[121,'U'],[124,'A'],[128,'E'],[132,'M'],[135,'A'],[142,'E'],[149,'REST']])
line('rowan2',174,211,'I was counting on that.',[[175,'A'],[178,'U'],[181,'A'],[184,'REST'],[187,'A'],[190,'U'],[193,'E'],[196,'O'],[200,'REST'],[204,'A'],[211,'REST']])
for name,x in signals.items():save(name+'.wav',x)
with open('cues.json','w') as f:json.dump(cues,f,indent=2)
def band(hz,width):
    hz_bins=np.fft.rfftfreq(N,1/R)
    x=rng.standard_normal(N)
    y=np.fft.irfft(np.fft.rfft(x)*np.exp(-.5*((hz_bins-hz)/width)**2))
    return y/np.std(y)
def tone(hz):
    return np.sin(np.cumsum(hz)*2*np.pi/R)
def slide(x,s):
    i=int(s*R)
    return np.r_[np.zeros(i),x[:-i]]
# Retreating railcar, brushing wind and short reflections from the station walls.
motor=tone(82+19*np.exp(-.44*T))*.31+tone(124+27*np.exp(-.44*T))*.13
rails=.55*band(112,50)+.32*band(365,140)+.07*band(2400,680)+motor
rails*=.029*np.exp(-.58*T)
for t0 in [.067,.197,.712,.843,1.41,1.55,2.13,2.27,2.87,3.02]:
    t=np.arange(int(.22*R))/R
    j=int(t0*R)
    rails[j:j+len(t)]+=.036*np.exp(-t0*.8)*np.exp(-27*t)*(1-np.exp(-820*t))*(np.sin(t*2*np.pi*194)+.4*np.sin(t*2*np.pi*619)+.15*rng.standard_normal(len(t)))
# Distant two-note natural calls between phrases.
calls=np.zeros(N)
for ts in [2.16,5.99,8.99]:
    for t0,h,ampl in [(ts,2370,.004),(ts+.141,2710,.0026)]:
        t=np.arange(int(.126*R))/R
        j=int(t0*R)
        calls[j:j+len(t)]+=ampl*np.sin(np.pi*t/t[-1])**2*tone(h+395*np.sin(np.pi*t/t[-1]))
wind=.0029*band(314,142)+.0007*band(1400,560)
wind*=.76+.23*np.cos(T*2.7+.32)
channels=[]
for side in [-1,1]:
    dry=signals['mira']*(1-.046*side)+signals['rowan']*(1+.046*side)
    voice=dry+slide(dry,.049+.008*side)*.047+slide(dry,.094-.007*side)*.018
    air=wind+.0013*band(512,258)+.00054*band(2850,1810)
    air+=calls*(1+.32*side)+rails*(1+.26*side)
    channels.append(voice+air*np.minimum(1,T/.04)*np.minimum(1,(10-T)/.45))
mix=np.column_stack(channels)
save('dialogue.wav',mix)
