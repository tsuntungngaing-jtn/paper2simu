"""One water circuit over heated silicon. Full-height posts or parallel ribs."""
import math
from .scientific_readback import number

SLOTS = {"geometry.diameter_m": "m", "geometry.header_m": "m", "geometry.rib_m": "m"}


def axis(extent, count, cuts):
    """Fit grid planes to feature edges without changing the number of cells."""
    nodes = [0., *sorted(cuts), extent]
    indices = [round(x*count/extent) for x in nodes]
    values = []
    for a,b,i,j in zip(nodes,nodes[1:],indices,indices[1:]):
        if b<=a or j<=i:
            raise ValueError("unresolved feature or clearance, increase in-plane cells")
        values.extend(a+(b-a)*k/(j-i) for k in range(j-i))
    return values+[extent]


def fitted_axis(extent, count, posts, radius):
    """Map each pitch onto a central square and two gap strips, fixed logical indices."""
    a = radius/math.sqrt(2)
    pitch = extent/posts
    coords = []
    inside = set()
    for n in range(posts):
        first,last = n*count//posts,(n+1)*count//posts
        cells = last-first
        if cells<6:
            raise ValueError("need at least six cells per pitch")
        left = max(1,cells//5)
        span = cells-2*left
        half = pitch/2
        mid = pitch*(n+.5)
        for k in range(cells):
            if k<left:
                u = -half+(half-a)*k/left
            elif k>left+span:
                u = a+(half-a)*(k-left-span)/left
            else:
                # Uniform angles on the circle, including both square corners.
                u = radius*math.sin((2*(k-left)/span-1)*math.pi/4)
                if k<left+span:
                    inside.add(first+k)
            if k==0:
                coords.append((n*pitch,0.,0.))
            else:
                coords.append((mid+u,min(1,abs(u)/a),
                               u if abs(u)<=a else math.copysign(a*(half-abs(u))/(half-a),u)))
    coords.append((extent,0.,0.))
    return coords,inside


def pins(p,cols,rows,radius):
    nx,ny,_,_=p["cells"]
    x,ix=fitted_axis(p["length_m"],nx,cols,radius)
    y,iy=fitted_axis(p["width_m"],ny,rows,radius)
    def node(i,j):
        u,s,du=x[i]
        v,t,dv=y[j]
        # On each post side the displaced coordinates satisfy x²+y²=r².
        # Gap strips interpolate to the unchanged pitch boundary.
        return u+du*(math.sqrt(2-t*t)-1),v+dv*(math.sqrt(2-s*s)-1)
    return node,{(i,j) for i in ix for j in iy}


def measure(node,nx,ny,mask):
    area=perimeter=0.
    smallest=math.inf
    for j in range(ny):
        for i in range(nx):
            q=[node(i,j),node(i+1,j),node(i+1,j+1),node(i,j+1)]
            edges=[(b[0]-a[0],b[1]-a[1]) for a,b in zip(q,q[1:]+q[:1])]
            jac=[a[0]*b[1]-b[0]*a[1] for a,b in zip(edges,edges[1:]+edges[:1])]
            smallest=min(smallest,*jac)
            if (i,j) in mask:
                area+=(jac[0]+jac[2])/2
                for side,other in enumerate(((i,j-1),(i+1,j),(i,j+1),(i-1,j))):
                    if other not in mask:
                        perimeter+=math.hypot(*edges[side])
    if smallest<=0 or not math.isfinite(smallest):
        raise ValueError("folded or collapsed mesh")
    return area,perimeter,smallest


def layout(p):
    g = p["geometry"]
    nx,ny,_,_ = p["cells"]
    l,w = p["length_m"],p["width_m"]
    if not isinstance(g,dict):
        raise ValueError("geometry must be an object")
    def count(key):
        n = g[key]
        if type(n)!=int or not 0<n<=max(nx,ny):
            raise ValueError("invalid feature count")
        return n
    if g.get("kind")=="pin_fin" and set(g)=={"kind","rows","columns","diameter_m"}:
        cols,rows = count("columns"),count("rows")
        dx,dy = l/cols,w/rows
        radius = number(g["diameter_m"],True)/2
        if 2*radius>=min(dx,dy):
            raise ValueError("overlapping posts")
        node,mask=pins(p,cols,rows,radius)
        expected = rows*cols
    elif g.get("kind")=="manifold" and set(g)=={"kind","channels","header_m","rib_m"}:
        m = count("channels")
        h,r = number(g["header_m"],True),number(g["rib_m"],True)
        gap = (w-(m-1)*r)/m
        if m<2 or gap<=0 or h>=l/2:
            raise ValueError("closed header or branch")
        x = axis(l,nx,[h,l-h])
        y = axis(w,ny,[i*(gap+r)+gap+s for i in range(m-1) for s in (0,r)])
        def solid(a,b):
            return h<a<l-h and b%(gap+r)>gap
        mask = {(i,j) for i in range(nx) for j in range(ny)
                if solid((x[i]+x[i+1])/2,(y[j]+y[j+1])/2)}
        def node(i,j):
            return x[i],y[j]
        expected = m-1
    else:
        raise ValueError("unsupported pin_fin or manifold dimensions")
    if any(i in (0,nx-1) or j in (0,ny-1) for i,j in mask):
        raise ValueError("feature touches outer wall")
    def components(todo):
        n = 0
        while todo:
            n += 1
            stack = [todo.pop()]
            while stack:
                i,j = stack.pop()
                for k in ((i+1,j),(i-1,j),(i,j-1),(i,j+1)):
                    if k in todo:
                        todo.remove(k)
                        stack.append(k)
        return n
    if components(set(mask))!=expected or components(
            {(i,j) for i in range(nx) for j in range(ny)}-mask)!=1:
        raise ValueError("missing feature or disconnected fluid")
    return node,mask


def summary(p):
    node,mask = layout(p)
    nx,ny,nf,ns = p["cells"]
    area,perimeter,smallest=measure(node,nx,ny,mask)
    g=p["geometry"]
    if g["kind"]=="pin_fin":
        analytic=g["rows"]*g["columns"]*math.pi*g["diameter_m"]
        reference=dict(exact_perimeter_m=analytic,exact_area_m2=analytic*g["diameter_m"]/4)
    else:
        reference={}

    return dict(kind=p["geometry"]["kind"],solid_cells=nx*ny*ns+len(mask)*nf,
                fluid_cells=(nx*ny-len(mask))*nf,
                water_m3=(p["length_m"]*p["width_m"]-area)*p["height_m"],
                feature_area_m2=area, inlet_area_m2=p["width_m"]*p["height_m"],
                perimeter_m=perimeter,min_corner_jacobian_m2=smallest,
                approximation="inscribed_polygon" if reference else "aligned",**reference)
