"""Bounded seekable original-source access; no full-corpus fallback or credentials."""
import re
import urllib.error
import urllib.request


def public_yandex_archive(url,path,opener,check=lambda:None):
    """Normal public-file download API; temporary delivery URL stays in memory.

    No account, token, credential or stored CDN link. The caller still checks
    exact TAR header and original member SHA256 after the public redirect.
    """
    import json
    from urllib.parse import urlsplit,urlencode
    origin=urlsplit(url)
    if (origin.scheme!='https' or origin.hostname!='disk.yandex.ru' or origin.username or
            origin.query or origin.fragment or not re.fullmatch(r'/d/[A-Za-z0-9_-]+',origin.path) or
            not re.fullmatch(r'/[^/\\]+\.tar',path)):
        raise ValueError('Invalid original public archive identity')
    check()
    request=urllib.request.Request('https://cloud-api.yandex.net/v1/disk/public/resources/download?'+urlencode(dict(public_key=url,path=path)),headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
    with opener(request,timeout=30) as response:raw=response.read(65537)
    if len(raw)>65536:raise ValueError('Public archive response exceeds budget')
    document=json.loads(raw);href=document.get('href','');target=urlsplit(href)
    if (document.get('method')!='GET' or target.scheme!='https' or target.hostname!='downloader.disk.yandex.ru' or
            target.username or target.fragment):raise ValueError('Unexpected public archive delivery origin')
    check();return href


class HTTPRanges:
    def __init__(self,url,opener,check=lambda:None):
        self.url,self.opener,self.check=url,opener,check
        self.position,self.total,self.transferred=0,None,0
        self.prefetch=65536
        self.cached_start,self.cached=0,b''
        self.fetch(0,0)

    def fetch(self,first,last):
        self.check()
        size=last-first+1
        if size>16*1024**2 or self.transferred+size>48*1024**2:
            raise ValueError('Reference exceeds bounded HTTP range budget')
        req=urllib.request.Request(self.url,headers={
            'User-Agent':'NVDA Sonata Sherpa Voices','Range':'bytes=%d-%d'%(first,last)})
        try:
            response=self.opener(req,timeout=30)
        except urllib.error.HTTPError as error:
            raise RuntimeError('Source returned HTTP %d; try again later'%error.code) from error
        with response:
            match=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',response.headers.get('Content-Range',''))
            if getattr(response,'status',None)!=206 or not match:
                raise ValueError('Source must support precise HTTP range downloads')
            begin,end,total=map(int,match.groups())
            if (begin,end)!=(first,last) or (self.total is not None and self.total!=total) or end>=total:
                raise ValueError('Source returned a different range or size')
            self.total=total
            blocks,received=[],0
            while received<size:
                self.check()
                block=response.read(min(65536,size-received))
                if not block:raise ValueError('Truncated HTTP range response')
                blocks.append(block);received+=len(block)
            self.transferred+=received
            self.check()
            return b''.join(blocks)

    def seek(self,offset,whence=0):
        value=offset if whence==0 else self.position+offset if whence==1 else self.total+offset if whence==2 else -1
        if not 0<=value<=self.total:raise ValueError('Invalid reference seek')
        self.position=value
        return value

    def tell(self):return self.position
    def seekable(self):return True

    def read(self,size=-1):
        size=self.total-self.position if size<0 else min(size,self.total-self.position)
        if not size:return b''
        if not (self.cached_start<=self.position and self.position+size<=self.cached_start+len(self.cached)):
            start=self.position//65536*65536 if self.prefetch else self.position
            end=min(self.total-1,((self.position+size+65535)//65536)*65536-1) if self.prefetch else self.position+size-1
            if end-start+1>16*1024**2:start,end=self.position,self.position+size-1
            try:self.cached_start,self.cached=start,self.fetch(start,end)
            except InterruptedError:raise
            except OSError as error:raise RuntimeError('Source unavailable: '+str(error)) from error
        offset=self.position-self.cached_start
        raw=self.cached[offset:offset+size];self.position+=len(raw)
        return raw
