#!/usr/bin/env python3
"""Konkrete Hybrid-IPC-Integration: lokale Storage/Photo/File-Pipeline.

Metadaten (<1KB) über UDS, große Datei-Chunks über Shared Memory (zero-copy handoff).
Dedup per SHA256, schreibt in Content-Addressed Storage.
"""
from __future__ import annotations
import hashlib, json, os, shutil, socket, struct, threading, time, uuid
from multiprocessing import shared_memory
from typing import Dict, Any, Optional

UDS_PATH = "/tmp/aion_storage_pipeline.sock"
STORE_DIR = "/root/coding/AI-Desktop-evolution-engine/storage_cas"
META_LIMIT = 1024
MAGIC=b"ASPL1"
HDR=struct.Struct("!5sI")

def _send(conn,obj,blob=b""):
    meta=json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode("utf-8")
    conn.sendall(HDR.pack(MAGIC,len(meta))+meta+struct.pack("!I",len(blob))+blob)
def _recvn(conn,n):
    b=bytearray()
    while len(b)<n:
        c=conn.recv(n-len(b))
        if not c: raise ConnectionError("closed")
        b.extend(c)
    return bytes(b)
def _recv(conn):
    magic,ml=HDR.unpack(_recvn(conn,HDR.size))
    if magic!=MAGIC: raise ValueError("bad magic")
    meta=json.loads(_recvn(conn,ml).decode("utf-8"))
    bl=struct.unpack("!I",_recvn(conn,4))[0]
    blob=_recvn(conn,bl) if bl else b""
    return meta,blob

class StoragePipelineServer:
    def __init__(self, uds_path=UDS_PATH, store_dir=STORE_DIR, meta_limit=META_LIMIT):
        self.uds_path=uds_path; self.store_dir=store_dir; self.meta_limit=meta_limit
        self._sock=None; self._running=False
        os.makedirs(self.store_dir, exist_ok=True)

    def start(self):
        if os.path.exists(self.uds_path): os.unlink(self.uds_path)
        s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); s.bind(self.uds_path); s.listen(32)
        self._sock=s; self._running=True
        threading.Thread(target=self._loop,daemon=True).start()

    def _loop(self):
        while self._running:
            try: conn,_=self._sock.accept()
            except OSError: break
            threading.Thread(target=self._handle,args=(conn,),daemon=True).start()

    def _handle(self,conn):
        with conn:
            meta, _ = _recv(conn)
            payload=b""
            transport=meta.get("transport")
            if transport=="shm":
                shm=shared_memory.SharedMemory(name=meta["shm_name"])
                try: payload=bytes(shm.buf[:int(meta["size"])])
                finally: shm.close()
            else:
                payload=(meta.get("inline_payload") or "").encode("latin1")
            digest=hashlib.sha256(payload).hexdigest()
            name=meta.get("name") or digest
            ext=os.path.splitext(name)[1]
            out=os.path.join(self.store_dir, digest[:2], digest+ext)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            existed=os.path.exists(out)
            if not existed:
                tmp=out+".tmp."+uuid.uuid4().hex
                with open(tmp,"wb") as f: f.write(payload)
                os.replace(tmp,out)
            resp={"ok":True,"sha256":digest,"stored":out,"bytes":len(payload),"dedup":existed,"transport":transport}
            _send(conn,resp)

    def stop(self):
        self._running=False
        try: self._sock.close()
        except: pass
        try: os.unlink(self.uds_path)
        except: pass

class StoragePipelineClient:
    def __init__(self, uds_path=UDS_PATH, meta_limit=META_LIMIT):
        self.uds_path=uds_path; self.meta_limit=meta_limit
    def ingest_bytes(self, name:str, data:bytes) -> Dict[str,Any]:
        meta={"name":name,"size":len(data),"ts":time.time()}
        shm=None
        try:
            if len(data)>self.meta_limit:
                shm=shared_memory.SharedMemory(create=True,size=len(data))
                shm.buf[:len(data)]=data
                meta.update({"transport":"shm","shm_name":shm.name})
            else:
                meta.update({"transport":"uds","inline_payload":data.decode('latin1')})
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
                conn.connect(self.uds_path)
                _send(conn,meta)
                resp,_=_recv(conn)
            return resp
        finally:
            if shm is not None:
                shm.close(); shm.unlink()
    def ingest_file(self, path:str) -> Dict[str,Any]:
        with open(path,'rb') as f: data=f.read()
        return self.ingest_bytes(os.path.basename(path), data)

def self_test():
    uds=f"/tmp/aion_storage_pipeline_{os.getpid()}.sock"
    store=f"/tmp/aion_cas_{os.getpid()}"
    srv=StoragePipelineServer(uds_path=uds, store_dir=store); srv.start(); time.sleep(0.05)
    cli=StoragePipelineClient(uds_path=uds)
    r1=cli.ingest_bytes("small.txt", b"hello")
    big=os.urandom(256*1024)
    r2=cli.ingest_bytes("photo.bin", big)
    r3=cli.ingest_bytes("photo_copy.bin", big)
    srv.stop(); shutil.rmtree(store, ignore_errors=True)
    return {"small":r1,"big":r2,"dedup":r3, "ok": r1["ok"] and r2["ok"] and r3["dedup"] and r2["transport"]=="shm" and r1["transport"]=="uds"}

if __name__=='__main__':
    print(json.dumps(self_test(), ensure_ascii=False))
