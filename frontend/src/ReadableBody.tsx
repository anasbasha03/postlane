import DOMPurify from 'dompurify';
import {visibleEmailHtml} from './emailVisibility';
// Email text remains escaped by React. Only explicit http(s) links become anchors.
export default function ReadableBody({text}:{text:string}){
 let plain=text;
 if(/<\/?(?:html|body|div|p|table|a|br|img)\b/i.test(plain)) {
   const fragment=DOMPurify.sanitize(visibleEmailHtml(plain),{RETURN_DOM_FRAGMENT:true,FORBID_TAGS:['style','script','img']});
   fragment.querySelectorAll('br,p,div,tr,li').forEach(node=>node.append(document.createTextNode('\n')));
   plain=fragment.textContent||'';
 }
 const clean=plain.replace(/\r\n?/g,'\n').replace(/[ \t]+\n/g,'\n').replace(/\n[ \t]*\n(?:[ \t]*\n)+/g,'\n\n').trim();
 return <>{clean.split(/(https?:\/\/[^\s<>"']+)/g).map((part,i)=>/^https?:\/\//.test(part)?<a key={i} href={part} target="_blank" rel="noopener noreferrer">{part}</a>:part)}</>;
}
