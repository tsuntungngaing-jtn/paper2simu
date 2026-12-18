from server.parameter_learning import select

def test_response():
    def row(a,b,y):
        return dict(point=dict(a=a,b=b,c=5),residuals=dict(y=y))
    r=[row(0,0,2),row(1,0,6),row(0,1,3)]
    bounds=dict(a=(0,1),b=(0,1))
    assert not select(r[:2],r[0],bounds,r)
    k,p,m,s=select(r,r[0],bounds,r)
    assert k=="a" and p==dict(a=.5,b=0,c=5)
    r.append(row(.5,0,7))
    assert select(r,r[0],bounds,r)[3]["axes"]["a"]["possible_extrema"]["y"][0]["kind"]=="peak"
    assert not select([r[0],row(1,0,float('nan'))],r[0],{'a':(0,1)},r)
