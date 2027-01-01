"""OpenTM2 test-arena protocol. Inputs are the player's local files only."""
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess

# key: name, model file, terrain file, sky color, extra arena.ini lines. The color is the game's own for Los Angeles,
# Paris and Holland, and picked by eye for the rest.
LEVELS={
    "LA":("Los Angeles","FREEWAY","FWY",(60,45,21),["lightning1 = -4608, -2192, 800, 2000"]),
    "MOSCOW":("Moscow","DISH","DISH",(24,24,48),[]),
    "PARIS":("Paris","PARIS","PARIS",(80,105,110),["warp1 = -384, 7920, 192, 0, 7584, 832, 2","warp2 = 0, -6144, 232, 0, -6144, 1344, 2"]),
    "AMAZONIA":("Amazonia","ISLANDS","LAVA",(60,45,21),[]),
    "NEWYORK":("New York","ROOF","ROOF",(24,24,48),["fall_limit = 5400","roof_chase = 1"]),
    "ANTARCTICA":("Antarctica","GLACIER","ICE",(60,80,110),["fall_limit = 3000"]),
    "HOLLAND":("Holland","DEN","DEN",(143,111,80),["warp1 = 4800, 4600, 24, 4072, 3960, 520, 2","warp2 = 4752, -4960, 24, 4112, -4160, 520, 2",
        "warp1_exit = 46, 9","warp2_exit = 47, 38","warp3_exit = 47, 38","health_spot = -1168, -6200"]),
    "HONGKONG":("Hong Kong","HKONG","HKONG",(40,36,60),["lightning1 = 0, 0, 2560, 2800"]),
}

def level_paths(key):
    _,model,terrain,_,_=LEVELS[key]
    return tuple(f"{folder}/{stem}.{ext}" for folder,stem,ext in
                 (("DMD",model,"DMD"),("TMS",model,"TMS"),("TERRAIN",terrain,"PTS"),("TERRAIN",terrain,"GRP"),("TERRAIN",terrain,"RMP")))

LA_FILES=level_paths("LA")
EXT=("dmd","tms","pts","grp","rmp")
FLAGS=getattr(subprocess,"CREATE_NO_WINDOW",0)

RAMP_SINK=48  # A ramp's solid part stays under its drivable surface, or it snags the car
SPACING=800  # OpenTM2 moves a car that starts within 700 units of another
ITEMS={401:"Fire missile",403:"Homing missile",404:"Power missile",406:"Remote bomb",411:"Napalm",
       413:"Ricochet bomb",417:"Full health",418:"Health",419:"Lightning",430:"Turbo"}
ITEM_LIMIT=128  # pickup places OpenTM2 holds (1.1.41; older builds load the first 50)
TELEPORTERS=8  # teleN lines OpenTM2 reads
PADS={"warp1":694,"warp2":695,"warp3":696}  # the ids of the invisible boxes that are the warp pads

def find_install():
    # No machine-specific paths in the add-on or archive.
    game=os.getenv("OPENTM2_EXE") or shutil.which("OpenTM2.exe") or ""
    disc=os.getenv("OPENTM2_TRACK01","")
    if not game:
        for base in (Path.home()/"Games", Path.home()/"Documents"/"Games",
                     *[Path(letter+":/Games") for letter in "CDE" if os.name=="nt"]):
            for folder in (base/"OpenTM2",base/"PS1"/"Twisted Metal 2 (USA)"/"OpenTM2"):
                if (folder/"OpenTM2.exe").is_file():
                    game=str(folder/"OpenTM2.exe")
                    break
            if game: break
    if game and not disc:
        disc=track_for(Path(game))
    return game,disc

def track_for(exe):
    ini=exe.with_suffix(".ini")
    if not ini.is_file(): return ""
    match=re.search(r'(?mi)^\s*disc\s*=\s*(.+)$',ini.read_text("utf-8-sig",errors="replace"))
    if not match: return ""
    cue=exe.parent/match[1].strip().strip('"')
    if cue.suffix.lower()!=".cue" or not cue.is_file(): return ""
    item=re.search(r'(?mi)^\s*FILE\s+"(.+?)"\s+BINARY',cue.read_text("utf-8-sig",errors="replace"))
    return str(cue.parent/item[1]) if item else ""

def probe(exe,*args):
    if not exe.is_file() or exe.name.lower() not in ("opentm2.exe","opentm2"):
        raise ValueError("Choose your installed OpenTM2 executable in Drive")
    result=subprocess.run([str(exe),*map(str,args)],cwd=exe.parent,stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT,timeout=12,creationflags=FLAGS)
    output=result.stdout.decode("utf-8",errors="replace").strip()
    if result.returncode:
        raise ValueError(output[-650:] or f"OpenTM2 check failed ({result.returncode})")
    return output

def supported(exe):
    if "test-arena" not in probe(exe,"--features"):
        raise ValueError("This OpenTM2 build does not advertise test-arena support")

def settings(exe,work,enemies):
    ini=exe.with_suffix(".ini")
    if not ini.is_file(): raise ValueError("Finish OpenTM2 first-run setup before testing")
    data=ini.read_text("utf-8-sig",errors="strict")
    for name,value in (("window","window"),("discord","off"),("discord_join","off"),("record","off"),
                       ("spawn_spacing","on" if enemies else "off")):
        data=re.sub(r"(?mi)^"+name+r"[ \t]*=.*$",name+" = "+value,data)
    path=work/"play.ini"
    path.write_text(data,encoding="utf8")
    return path

def command(exe,folder,car,enemies):
    probe(exe,"--check-mod",folder)
    args=[str(exe),"--settings",str(settings(exe,folder.parent,enemies)),"--test-arena",str(folder),"--enemies",str(enemies)]
    if car and car!="NONE": args+=["--car",car]
    return args

def environment():
    """The logo and title movies end on Start. The game's own test hook presses it for us.

    Presses are counted in VBlanks and end before the arena loads, so none can pause the match.
    A build without the hook ignores this and plays the movies."""
    presses=",".join(f"{v}:start,{v+4}:-" for v in range(60,200,12))
    return {**os.environ,"TM2PC_PAD1_SCRIPT":presses}

def card(w,h):
    size=w*h*3
    header=struct.pack("<2sIHHIIiiHHIIiiII",b"BM",54+size,0,0,54,40,w,h,1,24,0,size,0,0,0,0)
    return header+b"".join((b"\x4a\x32\x21" if y<h-14 else b"\x94\xd4\x24")*w for y in range(h))

def choose_starts(pts,count,first=0,cars=10):
    """The game picks at random from this list. One car gets the exact point. More get the nearest
    points that are far enough apart, so a match begins around the place being edited."""
    if cars<=1: return [first]
    xy=[struct.unpack_from("<ii",pts,i*24) for i in range(count)]
    chosen=[first]
    for gap in (SPACING,SPACING//2,1):
        for i in sorted(range(count),key=lambda i:math.dist(xy[i],xy[first])):
            if len(chosen)>=min(cars+2,15): return chosen
            if i not in chosen and all(math.dist(xy[i],xy[j])>=gap for j in chosen): chosen.append(i)
    return chosen

def nearest_point(pts,count,spot):
    return min(range(count),key=lambda i:math.dist(struct.unpack_from("<iih",pts,i*24),spot))

def level_config(files,count,first=0,cars=10,key="LA"):
    sections=files["grp"][0x1790]
    if not 0<sections<=35: raise ValueError("Unexpected terrain layout")
    surfaces=max(files["grp"][0x176d:0x176d+sections])+1
    if not (0<count<=140 and surfaces<=len(files['rmp'])//28):
        raise ValueError("Unexpected terrain layout")
    name,_,_,sky,_=LEVELS[key]
    return dict(name=("LA" if key=="LA" else name)+" Drive Test",sky=", ".join(map(str,sky)),points=count,sections=sections,
                surfaces=surfaces,starts=", ".join(map(str,choose_starts(files["pts"],count,first,cars))))

def find_root(data,ident=1):
    """Offset of the pointer to a top node. 1 is the arena, 2 its sky. Their order differs between levels."""
    base,count=struct.unpack_from("<I",data,12)[0],struct.unpack_from("<I",data,24)[0]
    for i in range(min(count,64)):
        node=struct.unpack_from("<I",data,28+4*i)[0]-base
        if 0<=node<=len(data)-24 and data[node]==1 and struct.unpack_from("<H",data,node+2)[0]==ident: return 28+4*i
    return 28+4*(ident-1)

def write_level(out,files,info,lines=()):
    out.mkdir()
    for ext in EXT: (out/("arena."+ext)).write_bytes(files[ext])
    (out/"arena.ini").write_text("[arena]\n"+"".join(f"{k} = {v}\n" for k,v in info.items())+"".join(l+"\n" for l in lines),encoding="ascii")
    (out/"mod.ini").write_text("[mod]\nid = drive-test\nname = LA Drive Test\nkind = arena\nuid = "+os.urandom(16).hex()+"\ngame_version = 1\n",encoding="ascii")
    for name,w,h in (("card",344,260),("lineup",320,240)):
        (out/(name+".bmp")).write_bytes(card(w,h))

def xyz(point):
    p=tuple(round(n*100) for n in point)
    if len(p)!=3 or any(abs(n)>32767 for n in p):
        raise ValueError("Move edited objects within the map coordinate limits")
    return p

def update_points(pts,count,objects,world):
    data=bytearray(pts)
    seen=set()
    for obj in objects:
        if "ad_node" not in obj: continue
        i=obj["ad_node"]
        if not isinstance(i,int) or i in seen or not 0<=i<count:
            raise ValueError("Duplicate or invalid route point")
        seen.add(i)
        struct.pack_into("<iih",data,i*24,*xyz(world(obj).translation))
    if len(seen)!=count: raise ValueError("Missing route points. Undo deletion before testing.")
    return data



def solid(points,sink=0):
    """Six inward planes for the editor's upright barrier or ramp."""
    p=points
    center=[sum(x)/8 for x in zip(*p)]
    box=bytearray(80)
    struct.pack_into("<BBHBb",box,0,8,255,0,6,-1)
    for i,(a,b,c,d) in enumerate(((0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7),(0,1,2,3),(4,5,6,7))):
        u=[x-y for x,y in zip(p[b],p[a])]
        v=[x-y for x,y in zip(p[c],p[a])]
        n=[u[j-2]*v[j-1]-u[j-1]*v[j-2] for j in range(3)]
        length=math.hypot(*n)
        if length<1: raise ValueError("Collapsed barrier or ramp")
        sign=1 if sum((x-y)*z for x,y,z in zip(center,p[a],n))>0 else -1
        row=[round(sign*x*4096/length) for x in n]
        limit=-round(sum(x*y for x,y in zip(p[a],row))/4096)
        if abs(sum(x*y for x,y in zip(p[d],row))/4096+limit)>3:
            raise ValueError("Use only location, yaw and scale on ramps or barriers")
        if i==5: limit-=sink  # the top
        offset=16+32*(i//3)
        struct.pack_into("<3h",box,offset+6*(i%3),*row)
        struct.pack_into("<i",box,offset+20+4*(i%3),limit)
    return box


PROP_FACES=((3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7))  # bottom, top, four sides

def tiled(points,paint):
    """One painted side as a grid of textured quads, so the picture repeats instead of stretching.
    Adds the grid's corners to points and returns the polygon records."""
    tl,tr,bl,br=(points[i] for i in paint["order"])
    nx,ny=paint["tiles"]
    first=len(points)
    for j in range(ny+1):
        for i in range(nx+1):
            s,t=i/nx,j/ny
            points.append(tuple(round((1-t)*((1-s)*tl[k]+s*tr[k])+t*((1-s)*bl[k]+s*br[k])) for k in range(3)))
    words=[u|v<<8 for u,v in paint["uv"]]
    words[0]|=paint["clut"]<<16
    words[1]|=paint["page"]<<16
    out=bytearray()
    for j in range(ny):
        for i in range(nx):
            a=first+j*(nx+1)+i
            c=a+nx+1
            # Textured, double-sided quad, as the disc's own.
            out+=struct.pack("<4B4HI4B4I",4,1,9,9,a,a+1,c,c+1,0x95840000,*paint["tint"],0x2c,*words)
    return out,nx*ny

def open_root(data):
    """The arena's top node, ready to take more children: base address, pointer offset, a copy of the node."""
    base=struct.unpack_from("<I",data,12)[0]
    slot=find_root(data)
    root=struct.unpack_from("<I",data,slot)[0]-base
    if root<0 or root+24>len(data) or data[root]!=1:
        raise ValueError("Unsupported DMD environment root")
    return base,slot,data[root:root+24+4*data[root+20]]

def append(data,base,blob):
    data.extend(bytes((-len(data))%4))
    ptr=base+len(data)
    data.extend(blob)
    return ptr

def add_items(data,items):
    """More pickups. Each is a copy of one of the level's own pickup nodes, sharing its model, at a new place.
    items holds (offset of the node to copy, game x y z)."""
    if not items: return data
    data=bytearray(data)
    base,slot,head=open_root(data)
    if head[20]+len(items)>255: raise ValueError("Too many added items")
    for node,point in items:
        if data[node] not in (4,5): raise ValueError("This level's item cannot be copied")
        start,count,place=(20,18,4) if data[node]==4 else (40,38,24)
        blob=bytearray(data[node:node+start+4*data[node+count]])
        struct.pack_into("<3i",blob,place,*point)
        head+=struct.pack("<I",append(data,base,blob))
        head[20]+=1
    struct.pack_into("<I",data,slot,append(data,base,head))
    return data

def warp_pads(data):
    """Every warp pad box in the arena: (id, offset, where its parents put it)."""
    base=struct.unpack_from("<I",data,12)[0]
    def ptr(o):
        v=struct.unpack_from("<I",data,o)[0]
        return v-base if v else None
    found,seen=[],set()
    todo=[(ptr(find_root(data)),(0,0,0))]
    while todo:
        o,t=todo.pop()
        if o is None or (o,t) in seen: continue
        seen.add((o,t))
        op,_,ident=struct.unpack_from("<BBH",data,o)
        if op in (4,5): t=tuple(a+b for a,b in zip(t,struct.unpack_from("<3i",data,o+(4 if op==4 else 24))))
        if op==8 and ident in PADS.values(): found.append((ident,o,t))
        if op in (1,3,4,5,9):
            start,count={1:(24,20),3:(32,11),4:(20,18),5:(40,38),9:(16,6)}[op]
            kids=[ptr(o+start+4*i) for i in range(data[o+count])]
        elif op==2: kids=[ptr(ptr(o+20+4*j)+8) for j in range(struct.unpack_from("<I",data,o+16)[0])]
        elif op==11: kids=[ptr(o+8),ptr(o+12)]
        elif op==12: kids=[ptr(o+8+4*i) for i in range(struct.unpack_from("<H",data,o+6)[0])]
        else: kids=[]
        todo.extend((k,t) for k in kids)
    return found

def shifted(box,d):
    """A copy of a collision box, moved by d: only its six plane limits change."""
    box=bytearray(box)
    for side in range(2):
        for k in range(3):
            row=struct.unpack_from("<3h",box,16+32*side+6*k)
            at=16+32*side+20+4*k
            struct.pack_into("<i",box,at,struct.unpack_from("<i",box,at)[0]-round(sum(a*b for a,b in zip(row,d))/4096))
    return box

def move_pads(data,moves):
    """moves: pad id -> None to switch it off, or (old, new) game places to move it between.
    A pad is sunk far under the arena where it was. A moved one is added again under the top node."""
    pads=[p for p in warp_pads(data) if p[0] in moves]
    if not pads: return data
    data=bytearray(data)
    for ident,o,t in pads:
        box=data[o:o+80]
        data[o:o+80]=shifted(box,(0,0,-30000))
        if moves[ident] is None: continue
        old,new=moves[ident]
        base,slot,head=open_root(data)
        hit=append(data,base,shifted(box,tuple(b-a+c for a,b,c in zip(old,new,t))))
        head+=struct.pack("<I",append(data,base,struct.pack("<BBH3iiBBHI",1,0,0,*new,600,1,4,0,hit)))
        head[20]+=1
        head[21]|=4  # it has something solid below it
        struct.pack_into("<I",data,slot,append(data,base,head))
    return data

def add_props(files,info,props):
    """Append independent DXSP nodes and collision. Leave all existing pointers intact."""
    if not props: return
    data=bytearray(files["dmd"])
    base,slot,head=open_root(data)
    if head[20]+len(props)>255: raise ValueError("Too many test objects")
    def store(blob):
        return append(data,base,blob)
    ramps=[]
    for kind,p,*paint in props:
        ramp=kind=="RAMP"
        paint=paint[0] if paint and paint[0] else [None]*6
        points=list(p)
        # Double-sided quads in PS1 triangle-strip order: textured where painted, flat elsewhere.
        polys=bytearray()
        total=0
        for i,(a,b,c,d) in enumerate(PROP_FACES):
            if paint[i]:
                records,n=tiled(points,paint[i])
                polys+=records
                total+=n
                continue
            rgb=(250,168,36) if i==1 else (224,75,20) if (ramp or i%2==0) else (74,93,117)
            polys+=struct.pack("<4B4HI4B",0,1,5,5,a,b,d,c,0x91442000,*rgb,0x28)
            total+=1
        vp=store(b"".join(struct.pack("<3hH",*point,0) for point in points))
        center=[round(sum(axis)/8) for axis in zip(*p)]
        radius=math.ceil(max(math.dist(center,x) for x in p))+64
        shape=store(struct.pack("<BBH6I4i",0,255,0,vp,vp,base+len(data)+44,total,0x10000,0x2000,*center,radius)+polys)
        hit=store(solid(p,RAMP_SINK if ramp else 0))
        child=store(struct.pack("<BBH3iiBBH2I",1,0,0,*center,radius,2,4,0,shape,hit))
        head+=struct.pack("<I",child)
        head[20]+=1
        head[21]|=4
        if ramp: ramps.append(p)
    struct.pack_into("<I",data,slot,store(head))
    if len(data)>700*1024: raise ValueError("Test geometry exceeds the editor's level memory budget")
    files["dmd"]=data
    if ramps: add_ramps(files,info,ramps)


def add_ramps(files,info,ramps):
    """Extend each intersected section's range, preserving shared retail ranges."""
    g=bytearray(files["grp"])
    count=int(info["surfaces"])
    records=[files["rmp"][28*i:28*i+28] for i in range(count)]
    pending={}
    for p in ramps:
        x,y,z=p[4]
        dx,dy=p[5][0]-x,p[5][1]-y
        w=math.hypot(dx,dy)
        length=math.dist(p[7][:2],p[4][:2])
        if not (2<=w<32767 and 2<=length<32767): raise ValueError("Check ramp dimensions")
        row=struct.pack("<BBhhhhh4hii",0,1,-1,round(w),round(length),round(-4096*dy/w),round(4096*dx/w),
                        z,p[5][2],p[7][2],p[6][2],x,y)
        hits=0
        for section in range(int(info["sections"])):
            ox,oy,floor=struct.unpack_from("<3i",g,12+12*section)
            width=struct.unpack_from("<i",g,0x1b0+4*section)[0]
            depth=struct.unpack_from("<i",g,0x23c+4*section)[0]
            if floor>z+80: continue
            local=[(t[0]-ox,t[1]-oy) for t in p]
            if g[0x11d2+section]:  # a turned section
                sn,cs=(struct.unpack_from("<h",g,k+2*section)[0]/4096 for k in (0x2c8,0x30e))
                local=[(x*cs-y*sn,y*cs+x*sn) for x,y in local]
            if max(t[0] for t in local)<0 or min(t[0] for t in local)>width: continue
            if max(t[1] for t in local)<0 or min(t[1] for t in local)>depth: continue
            pending.setdefault(section,[]).append(row)
            hits+=1
        if not hits: raise ValueError("Move the ramp onto a driving section")
    for section,extra in pending.items():
        start,end=g[0x174a+section],g[0x176d+section]
        first=len(records)
        records.extend(extra+records[start:end+1])
        last=len(records)-1
        if last>=512: raise ValueError("Too many ramp surfaces. Remove a ramp.")
        if last>255:
            info["section"+str(section)]=f"{first}, {last}"
        else:
            g[0x174a+section],g[0x176d+section]=first,last
    files["rmp"]=b"".join(records).ljust(6300,b"\0")
    files["grp"]=g
    info["surfaces"]=len(records)

