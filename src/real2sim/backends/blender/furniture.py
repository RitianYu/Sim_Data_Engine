"""Standalone factory authoring script. Run headless with Blender, recipe folder after --."""
import bpy, json, sys, os
from pathlib import Path
from math import pi,sin,cos
from mathutils import Vector
import numpy as np
p=Path(sys.argv[-1])
r=json.loads((p/'recipe.json').read_text())
key=r['key']
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.unit_settings.system='METRIC'
parts=[]
def carrara():
    # Veins wrap and fold through warped, multi-scale value noise.
    rng=np.random.default_rng(341)
    h,w=1024,1536
    v,u=np.mgrid[:h,:w].astype('f')
    u/=w;v/=h
    def field(k):
        values=rng.normal(size=(k+2,k+2)).astype('f')
        x=(u*k).astype(int);y=(v*k).astype(int)
        a=(u*k-x);b=(v*k-y)
        a=a*a*(3-2*a);b=b*b*(3-2*b)
        return ((values[y,x]*(1-a)+values[y,x+1]*a)*(1-b)+(values[y+1,x]*(1-a)+values[y+1,x+1]*a)*b).astype('f')
    mass=field(4)
    grain=sum(field(2**i)*.55**(i-2) for i in range(2,10))
    vein=np.abs(np.sin(u*7+v*3.9+grain*1.26))
    seam=np.abs(np.sin(u*13-v*6+grain*3.1+mass*.65))
    light=(.79+.053*mass+.032*grain-.21*np.exp(-vein*11)-.16*np.exp(-vein*103)-.105*np.exp(-seam*42)-.05*field(240))
    out=np.ones((h,w,4),dtype='f')
    out[:,:,:3]=np.clip(light[:,:,None]*[1.,.969,.917],.05,1.)
    img=bpy.data.images.new('Bianco',width=w,height=h)
    img.colorspace_settings.name='sRGB'
    img.pixels.foreach_set(out.ravel())
    img.filepath_raw=str(p/'marble.png')
    img.file_format='PNG';img.save()
    return img.filepath_raw

def mat(name,hexcol,rough=.35,metal=0.,mapfile=None):
    m=bpy.data.materials.new(name)
    m.use_nodes=True
    bs=m.node_tree.nodes.get('Principled BSDF')
    col=[(int(hexcol[i:i+2],16)/255.)**2.2 for i in [0,2,4]]
    bs.inputs['Base Color'].default_value=col+[1.]
    bs.inputs['Metallic'].default_value=metal
    bs.inputs['Roughness'].default_value=rough
    if name=='glass':
        bs.inputs['Transmission Weight'].default_value=.92
        bs.inputs['IOR'].default_value=1.5
        bs.inputs['Alpha'].default_value=.21
    if mapfile:
        t=m.node_tree.nodes.new('ShaderNodeTexImage')
        t.image=bpy.data.images.load(str(mapfile))
        m.node_tree.links.new(t.outputs['Color'],bs.inputs['Base Color'])
    return m

mats={'brass':mat('brass','B78751',.26,.83),'iron':mat('iron','313632',.3,.68),
    'blue':mat('blue','17565A',.39,.1),'ivory':mat('ivory','E4DACA',.42),
    'rubber':mat('rubber','1B1B1C',.63),'trim':mat('trim','6F4027',.43),
    'alloy':mat('alloy','9AA2A2',.29,.76),'glass':mat('glass','A4DBD7',.045)}
if 'texture' in r:
    wood=Path(os.environ['REAL2SIM_ASSETS'])/'textures'/r['texture']['name']
    mats['wood']=mats['oak']=mat('wood','7D5227',.36,0.,wood)
if key=='marble_oval': mats['stone']=mat('stone','F2E9D9',.19,0.,carrara())

def finish(obj,name,material,bevel):
    obj.name=name
    obj.data.materials.append(mats[material])
    if bevel:
        b=obj.modifiers.new('Eased edges','BEVEL')
        b.width=bevel;b.segments=4;b.harden_normals=True
        obj.modifiers.new('Weighted normals','WEIGHTED_NORMAL')
    return obj

def box(x,y,z,sx,sy,sz,m,edge=.004,solid=True):
    bpy.ops.mesh.primitive_cube_add(size=1,location=(x,y,z))
    ob=bpy.context.object
    ob.dimensions=(sx,sy,sz)
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    finish(ob,'Frame',m,edge)
    if solid: parts.append(dict(kind='box',center=[x,y,z],size=[sx,sy,sz]))
def disk(x,y,z,r,h,m,edge=.001,solid=True):
    bpy.ops.mesh.primitive_cylinder_add(vertices=64,radius=r,depth=h,location=(x,y,z))
    finish(bpy.context.object,'Turned',m,edge)
    if solid:parts.append(dict(kind='cylinder',center=[x,y,z],size=[r,h]))
def ring(x,y,z,r,t,m):
    bpy.ops.mesh.primitive_torus_add(major_radius=r,minor_radius=t,major_segments=128,minor_segments=10,location=(x,y,z))
    finish(bpy.context.object,'Inlay',m,0)
def slab(o):
    poly=o['polygon'];h=o['z'];t=o['thickness']
    n=len(poly)
    mesh=bpy.data.meshes.new('Board')
    pts=[(x,y,z) for z in (h-t,h) for x,y in poly]
    faces=[list(reversed(range(n))),list(range(n,n*2))]
    faces.extend([j,(j+1)%n,(j+1)%n+n,j+n] for j in range(n))
    mesh.from_pydata(pts,[],faces)
    mesh.update()
    ob=bpy.data.objects.new(o['id'],mesh)
    bpy.context.collection.objects.link(ob)
    layer=mesh.uv_layers.new(name='st')
    for f in mesh.polygons:
        for i in f.loop_indices:
            x,y,z=pts[mesh.loops[i].vertex_index]
            uv=(.5+x/1.52,.5+(y-.1)/1.12)
            if f.index>=2:
                uv=(.5+(x if abs(f.normal.y)>.6 else y)/1.56,.48+(h-z)*1.8)
            layer.data[i].uv=uv
    finish(ob,o['id'],o['finish'],o['bevel'])
    if key=='live_edge':
        mesh.materials.append(mats['trim'])
        for f in list(mesh.polygons)[2:]:f.material_index=1

for o in r['panels']:slab(o)
if key=='glass_round':
    y=.155
    disk(0,y,.021,.285,.042,'iron',.006)
    ring(0,y,.043,.265,.005,'brass')
    disk(0,y,.338,.069,.592,'brass',.004)
    for i in range(20):
        a=2*pi*i/20
        disk(.067*cos(a),y+.067*sin(a),.338,.0065,.567,'iron',.001,False)
    disk(0,y,.649,.149,.03,'iron',.004)
    disk(0,y,.666,.136,.004,'rubber')
    ring(0,y,.675,.538,.0028,'brass')
    ring(0,y,.666,.472,.006,'iron')
    for i in range(4):
        a=i*pi/2
        box(.307*cos(a),y+.307*sin(a),.644,.34 if i%2==0 else .026,.026 if i%2==0 else .34,.032,'iron')
        disk(.465*cos(a),y+.465*sin(a),.664,.019,.008,'rubber')
elif key=='marble_oval':
    for x in [-.365,.365]:
        disk(x,.102,.021,.182,.042,'brass')
        disk(x,.102,.366,.155,.648,'ivory',.006)
        for i in range(36):
            a=i*2*pi/36
            disk(x+.153*cos(a),.102+.153*sin(a),.366,.010,.644,'ivory',.002,False)
        disk(x,.102,.7,.178,.02,'brass')
elif key=='live_edge':
    for x in [-.432,.432]:
        for y in [-.142,.33]:
            box(x,y,.324,.058,.052,.648,'iron')
        for z in [.026,.622]:box(x,.094,z,.058,.42,.052,'iron')
        for y in [-.144,.332]:
            for z in [.101,.531]:disk(x,y,z,.032,.007,'brass',.001,False)
    box(0,.094,.62,.806,.069,.056,'trim')
elif key=='corner_desk':
    for x,y in [(-.674,-.316),(-.674,.559),(-.108,.559),(.646,-.316),(.646,.094),(-.108,.09)]:
        box(x,y,.362,.054,.054,.678,'ivory')
        disk(x,y,.0115,.031,.023,'brass')
    box(-.012,-.27,.649,1.165,.049,.104,'ivory')
    box(-.378,.127,.649,.044,.733,.104,'ivory')
    box(.378,-.081,.568,.35,.29,.266,'ivory')
    for z in [.506,.634]:
        box(.378,-.235,z,.336,.018,.115,'blue')
        box(.378,-.256,z,.123,.024,.012,'brass',.003)
elif key=='split_level':
    for x,h in [(-.63,.652),(-.046,.652),(.046,.734),(.63,.734)]:
        for y in [-.307,.414]:
            box(x,y,h/2,.047,.047,h,'iron')
            disk(x,y,.011,.036,.022,'alloy',solid=False)
    for x,h in [(-.346,.652),(.346,.734)]:
        for y in [-.306,.414]:
            box(x,y,h-.047,.526,.038,.094,'iron')
            box(x,y-.021,h-.027,.511,.004,.004,'brass',.001,False)
    box(.011,.055,.683,.02,.85,.102,'trim')
elif key=='x5_stand':
    box(0,-.46,.704,.79,.117,.05,'iron')
    for x in [-.3,.3]:
        box(x,-.46,.347,.085,.085,.664,'alloy')
        box(x,-.46,.0075,.191,.115,.015,'iron')
        for dx in [-.077,.077]:
            for dy in [-.041,.041]:disk(x+dx,-.46+dy,.019,.009,.008,'alloy',.001,False)
        for side in [-1,1]:
            box(x+.025*side,-.503,.369,.004,.003,.57,'iron',.001,False)
    box(0,-.46,.211,.515,.061,.067,'iron')
else: raise KeyError(key)

bpy.context.view_layer.update()
bpy.ops.wm.usd_export(filepath=str(p/'visual.usdc'),root_prim_path='/Furniture',relative_paths=True,
    export_textures_mode='NEW',triangulate_meshes=True,generate_materialx_network=False)
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(p/'design.blend'),compress=True)
(p/'parts.json').write_text(json.dumps(parts,indent=2))
print('FURNITURE',key,len(parts),len(bpy.data.objects))
