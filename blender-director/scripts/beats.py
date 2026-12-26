"""Timing curves for editable human acting. Time is measured in scene frames."""
from bisect import bisect_right
from math import exp, cos,pi

def curve(f, *poses, rest=True):
    """A value that passes through rows of (frame, value) without going beyond them. Rows with several values, (frame, x, y), give a tuple.
    It comes to rest at the first and last row. With rest=False it is already moving there, as when a shot begins in the middle of a move."""
    if len(poses[0])>2:
        return tuple(curve(f,*((k[0],k[i]) for k in poses),rest=rest) for i in range(1,len(poses[0])))
    if f<=poses[0][0]:return poses[0][1]
    if f>=poses[-1][0]:return poses[-1][1]
    j=bisect_right([k[0] for k in poses],f)-1
    a,b=poses[j:j+2]
    d=b[0]-a[0]; x=(f-a[0])/d
    def slope(k):
        before,after=((q[1]-p[1])/(q[0]-p[0]) if p and q else None for p,q in ((poses[k-1] if k else None,poses[k]),(poses[k],poses[k+1] if k+1<len(poses) else None)))
        if before is None or after is None:return 0 if rest else after if before is None else before
        return 0 if before*after<=0 else 2*before*after/(before+after)
    return a[1]+(b[1]-a[1])*x*x*(3-2*x)+d*x*(1-x)*((1-x)*slope(j)-x*slope(j+1))

def pulse(f, center, width):
    return exp(-.5*((f-center)/width)**2)

def blink(f,*centers):
    """A quick close and slower return. Specify full-closure frames at 24 fps."""
    return max([0]+[curve(f,(c-2,0),(c-.3,.96),(c,1),(c+1,.76),(c+3.4,0)) for c in centers])

def speak(face, wav, cues, first, last, *, strength=.88):
    """Combine an isolated voice stem with timed lip shapes, including explicit closures.
    cues = iterable of (frame, shape) or (frame, shape, strength), in ascending order.
    Assumes the WAV starts at first and continues through last, including silent pauses.
    """
    import acting
    face.dialogue(str(wav),start=first,strength=strength)
    values=[]
    scene=face.scene
    for f in range(first,last+1):
        scene.frame_set(f)
        values.append(face.keys['jaw'].value)
    shape=[]
    for f,name,*amount in cues:
        v=amount[0] if amount else 1
        if shape and shape[-1][0]>=f:raise ValueError('Mouth cues need strictly increasing frames')
        if not 0<=v<=1:raise ValueError('Use 0..1 mouth strength')
        shape.append((f,*(q*v for q in acting.MOUTHS[name]),0 if name in ('M','REST') else 1))
    tracks=[[(s[0],s[k]) for s in shape] for k in range(1,5)]
    for i,v in enumerate(values):
        f=first+i
        jaw,rnd,wide,voice=[curve(f,*t) for t in tracks]
        y=values[min(i+1,len(values)-1)]
        face.key(f,jaw=min(.99,.45*jaw+.55*voice*(v*.44+y*.56)),round=rnd,wide=wide)
    scene.frame_set(first)
