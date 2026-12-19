"""Layer sound cues in Blender or render short original stereo melodic phrases with Python."""
from pathlib import Path
from math import pi, exp, cos, sin, sqrt
from array import array
import wave, sys

def cue(scene,path,frame,channel=1,gain=1,pack=True):
    """Add a sound at a Blender frame. Use an empty channel for overlapping cues."""
    p=Path(path).resolve(strict=True)
    seq=scene.sequence_editor_create()
    strip=seq.strips.new_sound(p.stem,str(p),channel,int(frame))
    strip.volume=gain
    if pack and not strip.sound.packed_file:strip.sound.pack()
    scene.render.use_sequencer=True
    scene.render.ffmpeg.audio_mixrate=48000
    scene.sync_mode='AUDIO_SYNC'
    return strip

def phrase(path,seconds,notes,*,level=.68):
    """A light felt-piano / wooden bell synth. Events=(seconds, MIDI key, decay seconds, strength, stereo pan -1..1)."""
    p=Path(path)
    if p.exists():raise FileExistsError(p)
    if not 0<seconds<=240 or not 0<level<=1:raise ValueError('Render individual musical phrases of at most 240 s')
    rate=48000
    n=round(seconds*rate)
    data=array('f',[0])*(n*2)
    for at,note,tau,vel,pan in notes:
        if at<0 or not 0<=note<=127 or tau<=0 or abs(pan)>1:raise ValueError('Check event values')
        start=round(at*rate)
        frequency=440*2**((note-69)/12)
        x=2*pi*frequency/rate
        for ear in (0,1):
            gain=vel*sqrt(.5+(ear-.5)*pan)
            step=x*(1+.00064*ear)
            for i in range(min(n-start,round(tau*6*rate))):
                t=i/rate
                v=step*i
                y=sin(v)+.33*sin(2.002*v)*exp(-t*3)+.12*sin(3.01*v)*exp(-t*6)+.20*sin(4.15*v)*exp(-t*17)
                data[(i+start)*2+ear]+=gain*y*min(1,t*350)*exp(-t/tau)
    gain=level*32767/max(.001,max(map(abs,data)))
    samples=array('h',(round(x*gain*min(1,(2*n-i-1)/(rate*.16))) for i,x in enumerate(data)))
    if sys.byteorder!='little':samples.byteswap()
    with wave.open(str(p),'wb') as w:
        w.setparams((2,2,rate,n,'NONE',''));w.writeframes(samples.tobytes())
    return p
