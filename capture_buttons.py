import mmap,struct,time,sys
m=mmap.mmap(-1,64+1728*960*4+256,tagname=r'Local\NeoUSBv1',access=mmap.ACCESS_READ)
start=time.monotonic()
prev=[None]*2
while time.monotonic()-start<float(sys.argv[1]):
    for i in range(2):
        b=64+1728*960*4+128*i
        seq,conn=struct.unpack_from('<Ii',m,b)
        a=struct.unpack_from('<11i',m,b+36)
        if seq and not seq&1 and conn==1 and prev[i]!=a and struct.unpack_from('<I',m,b)[0]==seq:
            print(round(time.monotonic()-start,2),i,*a,flush=True)
            prev[i]=a
    time.sleep(.012)
