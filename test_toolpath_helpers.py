"""Rasterize actual first-layer extrusion paths for the centred 100 mm fixture."""
import re,math
from pathlib import Path
from PIL import Image,ImageDraw

def read(path,layer=1):
 x=y=0.;z=0.;index=0;tool=-1;w=.42;f=0.;feature='';out=[]
 for line in Path(path).read_text().splitlines():
  if line.startswith('; Z_HEIGHT:'):
   z=float(line.split(':')[1])
   index+=1
   if index>layer:break
  if line.startswith('; LINE_WIDTH:'):w=float(line.split(':')[1])
  if line.startswith('; FEATURE:'):feature=line.split(':')[1].strip()
  if re.fullmatch(r'T\d+',line):tool=int(line[1:])
  if not re.match(r'G[0123] ',line):continue
  a={k:float(v) for k,v in re.findall(r'([XYEFIJP])(-?[\d.]+)',line)};nx,ny=a.get('X',x),a.get('Y',y);f=a.get('F',f)
  if index==layer and a.get('E',0)>0 and (x,y)!=(nx,ny) and feature!='Custom' and tool in (0,1):
   points=[(x,y),(nx,ny)]
   if line.startswith(('G2 ','G3 ')) and ('I' in a or 'J' in a):
    cx,cy=x+a.get('I',0),y+a.get('J',0);radius=math.hypot(x-cx,y-cy);start=math.atan2(y-cy,x-cx);end=math.atan2(ny-cy,nx-cx);delta=(end-start)%(2*math.pi) if line.startswith('G3 ') else -((start-end)%(2*math.pi));steps=max(2,math.ceil(abs(delta)*radius/.02));points=[(cx+radius*math.cos(start+delta*i/steps),cy+radius*math.sin(start+delta*i/steps)) for i in range(steps+1)]
   if all(99<=px<=201 and 109<=py<=211 for px,py in points):out.append((tool,points,w,f,a['E']))
  x,y=nx,ny
 return out

def layer_image(path,layer=1):
 segs=read(path,layer);image=Image.new('RGB',(2040,2040),'white');draw=ImageDraw.Draw(image)
 for tool in (1,0):
  for t,points,width,feed,extrusion in segs:
   if t!=tool:continue
   pixels=[(round(20+(x-100)*20),round(20+(y-110)*20)) for x,y in points]
   draw.line(pixels,fill='black' if t==0 else 'white',width=max(1,round(width*20)))
 return image,segs

def first_layer_image(path):
 return layer_image(path)
