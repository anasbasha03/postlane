import {useEffect, useMemo, useRef, useState} from 'react';
import DOMPurify from 'dompurify';
import ReadableBody from './ReadableBody';
import {visibleEmailHtml} from './emailVisibility';

// A narrow HTML allowlist plus a script-free sandbox keeps email content away
// from the dashboard. Sender CSS, forms, embeds and tracking pixels are removed.
function prepare(html:string, emailId:number, showImages:boolean) {
  const fragment=DOMPurify.sanitize(visibleEmailHtml(html),{
    ALLOWED_TAGS:['div','p','br','span','a','b','strong','em','i','u','s','h1','h2','h3','h4','h5','h6','blockquote','pre','code','ul','ol','li','hr','table','tbody','thead','tfoot','tr','td','th','img'],
    ALLOWED_ATTR:['href','src','alt','title','colspan','rowspan','dir','width'],
    ALLOW_DATA_ATTR:false,ALLOW_ARIA_ATTR:false,RETURN_DOM_FRAGMENT:true,
    ADD_URI_SAFE_ATTR:[],
  });
  let externalImages=0;
  fragment.querySelectorAll('a').forEach(link=>{
    const href=link.getAttribute('href')||'';
    if(!/^(https?:\/\/|mailto:|tel:)/i.test(href))link.removeAttribute('href');
    link.setAttribute('target','_blank');link.setAttribute('rel','noopener noreferrer');
  });
  fragment.querySelectorAll('img').forEach(image=>{
    const src=image.getAttribute('src')||'';
    image.removeAttribute('src');image.setAttribute('referrerpolicy','no-referrer');
    if(/^cid:/i.test(src)) {
      image.setAttribute('src',`/dashboard/emails/${emailId}/image?cid=${encodeURIComponent(src.slice(4))}`);
    } else if(/^https?:\/\//i.test(src)) {
      externalImages++;
      if(showImages)image.setAttribute('src',src.replace(/^http:/i,'https:'));
      else {const label=document.createElement('span');label.className='image-placeholder';label.textContent=image.alt ? `[Image: ${image.alt}]` : '[External image]';image.replaceWith(label);}
    } else if(/^data:image\/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+$/.test(src)&&src.length<4_000_004)image.setAttribute('src',src);
    else image.remove();
  });
  // Empty layout blocks and large runs of blank lines caused the reported gaps.
  fragment.querySelectorAll('p,div,tr').forEach(node=>{if(!node.textContent?.trim()&&!node.querySelector('img,.image-placeholder'))node.remove();});
  fragment.querySelectorAll('br').forEach(node=>{if(node.previousSibling instanceof Element&&node.previousSibling.tagName==='BR')node.remove();});
  const wrapper=document.createElement('div');wrapper.append(fragment);
  return {markup:wrapper.innerHTML,externalImages};
}

export default function EmailBody({emailId,text,html}:{emailId:number;text:string;html?:string|null}) {
  const [showImages,setShowImages]=useState(false);
  const [height,setHeight]=useState(240);
  const [theme,setTheme]=useState(document.documentElement.dataset.theme||'light');
  const [viewport,setViewport]=useState(window.innerWidth);
  const frame=useRef<HTMLIFrameElement>(null);
  const rich=html || (/<\/?(?:html|body|div|p|table|a|br|img)\b/i.test(text)?text:null);
  const content=useMemo(()=>rich?prepare(rich,emailId,showImages):null,[rich,emailId,showImages,viewport]);
  useEffect(()=>{
    const resized=()=>setViewport(window.innerWidth);
    window.addEventListener('resize',resized);
    return ()=>window.removeEventListener('resize',resized);
  },[]);
  useEffect(()=>{
    const observer=new MutationObserver(()=>setTheme(document.documentElement.dataset.theme||'light'));
    observer.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
    return ()=>observer.disconnect();
  },[]);
  useEffect(()=>{
    const element=frame.current;
    if(!element)return;
    let resize:ResizeObserver|undefined;
    const fit=()=>{
      const body=element.contentDocument?.body;
      if(!body)return;
      resize?.disconnect();
      const measure=()=>setHeight(Math.min(6000,Math.max(80,Math.ceil(body.getBoundingClientRect().height)+24)));
      resize=new ResizeObserver(measure);resize.observe(body);measure();
      body.querySelectorAll('img').forEach(img=>{img.addEventListener('error',()=>{img.replaceWith(document.createTextNode(img.alt?`[Image unavailable: ${img.alt}]`:'[Image unavailable]'));measure();},{once:true});});
    };
    element.addEventListener('load',fit);fit();
    return ()=>{element.removeEventListener('load',fit);resize?.disconnect();};
  },[content,theme]);
  if(!content)return <div className="plain-email"><ReadableBody text={text}/></div>;
  const dark=theme==='dark';
  const documentHtml=`<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'none'; style-src 'unsafe-inline'; img-src 'self' data: ${showImages?'https:':''}; base-uri 'none'; form-action 'none'"><style>
    html{color-scheme:${dark?'dark':'light'};}body{margin:0;background:${dark?'#192a27':'#ffffff'};color:${dark?'#edf7f1':'#20332b'};font:15px/1.55 'Segoe UI',sans-serif;overflow-wrap:anywhere;}
    p,div{margin:0 0 .65em;}h1,h2,h3,h4,h5,h6{margin:.7em 0 .4em;line-height:1.3;}a{color:${dark?'#83dab7':'#26785c'};}img{max-width:100%;height:auto;}table{border-collapse:collapse;max-width:100%;width:auto;}td,th{padding:4px;vertical-align:top;}pre{white-space:pre-wrap;font:inherit;}blockquote{margin:12px 0;padding-left:12px;border-left:3px solid ${dark?'#49685b':'#cddfd3'};}.image-placeholder{display:inline-block;padding:8px;border:1px solid ${dark?'#49685b':'#cddfd3'};font-size:13px;}hr{border:0;border-top:1px solid ${dark?'#49685b':'#cddfd3'};}
    </style></head><body>${content.markup}</body></html>`;
  return <div className="rich-email">
    {content.externalImages>0&&<div className="image-controls">{showImages?<span>External images are shown.</span>:<><span>This email has images hosted by the sender.</span><button className="secondary" onClick={()=>setShowImages(true)}>Show images</button><small>Loading them may tell the sender this email was opened.</small></>}</div>}
    <iframe ref={frame} title="Email message" sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox" referrerPolicy="no-referrer" srcDoc={documentHtml} style={{height}}/>
  </div>;
}
