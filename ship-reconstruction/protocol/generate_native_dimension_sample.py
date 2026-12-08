from pathlib import Path
import ezdxf
from s2lib.cad import read
root=Path(__file__).parent
D=ezdxf.new('R2018'); m=D.modelspace()
m.add_linear_dim(base=(0,5),p1=(0,0),p2=(3000,0),angle=0,text='<>').render()
m.add_aligned_dim(p1=(0,0),p2=(0,2000),distance=500,text='2 m').render()
m.add_radius_dim(center=(5000,5000),radius=750,angle=45,text='R<>').render()
b=D.blocks.new('SAMPLE_DIM_BLOCK'); b.add_linear_dim(base=(0,500),p1=(0,0),p2=(1000,0),angle=0).render()
m.add_blockref('SAMPLE_DIM_BLOCK',(10000,20000),dxfattribs={'xscale':2,'yscale':2,'rotation':90})
source=root/'native_dimension_synthetic.dxf'; D.saveas(source)
parsed=read(ezdxf.readfile(source)); (root/'native_dimension_synthetic.json').write_text(__import__('json').dumps(parsed['dimensions'],ensure_ascii=False,indent=2)+'\n')
print(f'{len(parsed["dimensions"])} records; units unknown; synthetic only')
