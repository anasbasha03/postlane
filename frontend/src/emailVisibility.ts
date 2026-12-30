import DOMPurify from 'dompurify';

const TAGS=['div','p','br','span','a','b','strong','em','i','u','s','h1','h2','h3','h4','h5','h6','blockquote','pre','code','ul','ol','li','hr','table','tbody','thead','tfoot','tr','td','th','img'];
const ATTRS=['href','src','alt','title','colspan','rowspan','dir','width'];
const PROPERTIES=['display','visibility','opacity','color','background-color','background-image','font-size','width','height'];
type Declaration={value:string;important:boolean;rank:number;order:number};
type Cascade=Map<string,Declaration>;
type Appearance={color:string;background:string;backgroundImage:boolean;fontSize:number;visibility:string};

// Compare colours without applying sender CSS or fetching its URLs/fonts.
const colourStyle=document.createElement('span').style;
const colourCanvas=document.createElement('canvas').getContext('2d');
function colour(value:string) {
  if(!value||!colourCanvas)return '';
  if(/^(inherit|initial|unset|revert|revert-layer|currentcolor)$/.test(value))return '';
  colourStyle.color='';colourStyle.color=value;
  if(!colourStyle.color)return '';
  colourCanvas.fillStyle='#010203';colourCanvas.fillStyle=colourStyle.color;
  const first=String(colourCanvas.fillStyle).toLowerCase();
  colourCanvas.fillStyle='#040506';colourCanvas.fillStyle=colourStyle.color;
  return first===String(colourCanvas.fillStyle).toLowerCase()?first:'';
}
function transparent(value:string) {
  return value==='transparent'||/^rgba\([^)]*,\s*0\s*\)$/.test(value);
}
function pixels(value:string, inherited:number) {
  const match=value.match(/^([\d.]+)(px|pt|em|rem|%)?$/);
  if(!match)return inherited;
  const number=Number(match[1]);
  if(!Number.isFinite(number))return inherited;
  switch(match[2]) {
    case 'pt':return number*4/3;
    case 'em':return number*inherited;
    case 'rem':return number*16;
    case '%':return number*inherited/100;
    default:return number;
  }
}
function assign(cascade:Cascade,style:CSSStyleDeclaration,rank:number,order:number) {
  for(const property of PROPERTIES) {
    const value=style.getPropertyValue(property).trim().toLowerCase();
    if(!value)continue;
    const declaration={value,important:style.getPropertyPriority(property)==='important',rank,order};
    const previous=cascade.get(property);
    if(!previous||Number(declaration.important)>Number(previous.important)||
      (declaration.important===previous.important&&(rank>previous.rank||(rank===previous.rank&&order>=previous.order)))) {
      cascade.set(property,declaration);
    }
  }
}
function specificity(selector:string) {
  // Common email selectors only. Complex functional selectors are skipped,
  // rather than guessing their cascade and possibly hiding real message text.
  if(/:(?:is|where|not|has)\(/i.test(selector))return null;
  const ids=(selector.match(/#[\w-]+/g)||[]).length;
  const classes=(selector.match(/\.[\w-]+|\[[^\]]*\]|:(?!:)[\w-]+(?:\([^)]*\))?/g)||[]).length;
  const tags=(selector.replace(/#[\w-]+|\.[\w-]+|\[[^\]]*\]|::?[\w-]+(?:\([^)]*\))?/g,'').match(/[a-z][\w-]*/gi)||[]).length;
  return ids*10000+classes*100+tags;
}

export function visibleEmailHtml(html:string) {
  // This first document is detached: CSS is inspected, never mounted/applied.
  // A second, strict sanitation below strips every sender style/class again.
  const source=DOMPurify.sanitize(html,{
    WHOLE_DOCUMENT:true,RETURN_DOM:true,
    ALLOWED_TAGS:[...TAGS,'html','head','body','style','font'],
    ALLOWED_ATTR:[...ATTRS,'height','style','class','id','hidden','bgcolor','color'],
    ALLOW_DATA_ATTR:false,ALLOW_ARIA_ATTR:false,
  }) as HTMLElement;
  const elements=Array.from(source.querySelectorAll<HTMLElement>('body,body *'));
  const cascades=new Map<Element,Cascade>(elements.map(element=>[element,new Map()]));
  let order=0;
  function rules(list:CSSRuleList,depth=0) {
    if(depth>8)return;
    for(const rule of Array.from(list)) {
      if(++order>1000)return;
      if(rule instanceof CSSMediaRule) {
        if(window.matchMedia(rule.conditionText).matches)rules(rule.cssRules,depth+1);
      } else if(rule instanceof CSSStyleRule) {
        for(const selector of rule.selectorText.split(',')) {
          const rank=specificity(selector);
          if(rank===null||selector.length>512)continue;
          try {
            for(const element of elements)if(element.matches(selector))assign(cascades.get(element)!,rule.style,rank,order);
          } catch { /* Ignore selectors unsupported by this browser. */ }
        }
      }
    }
  }
  for(const style of Array.from(source.querySelectorAll('style'))) {
    try {
      const sheet=new CSSStyleSheet();
      // Constructed stylesheets ignore @import and are never adopted anywhere.
      sheet.replaceSync((style.textContent||'').slice(0,250000));rules(sheet.cssRules);
    } catch { /* Invalid sender CSS must not break the reader. */ }
    style.remove();
  }
  for(const element of elements)assign(cascades.get(element)!,element.style,1000000,++order);

  function visit(element:HTMLElement,inherited:Appearance) {
    const cascade=cascades.get(element)!;
    const get=(property:string)=>cascade.get(property)?.value||'';
    const opacity=get('opacity');
    if(element.hasAttribute('hidden')||get('display')==='none'||(opacity!==''&&Number(opacity.replace(/%$/,''))<=0)) {
      element.remove();return;
    }
    const ownColour=get('color')||(element.tagName==='FONT'?element.getAttribute('color')||'':'');
    const colourValue=ownColour==='inherit'||ownColour==='currentcolor'?'':colour(ownColour);
    const ownBackground=colour(get('background-color')||element.getAttribute('bgcolor')||'');
    const hasBackground=ownBackground&&!transparent(ownBackground);
    const backgroundImage=get('background-image');
    const appearance:Appearance={
      color:colourValue||inherited.color,
      background:hasBackground?ownBackground:inherited.background,
      backgroundImage:(backgroundImage!==''&&backgroundImage!=='none')||(!hasBackground&&inherited.backgroundImage),
      fontSize:pixels(get('font-size'),inherited.fontSize),
      visibility:get('visibility')&&get('visibility')!=='inherit'?get('visibility'):inherited.visibility,
    };
    const hidden=appearance.visibility==='hidden'||appearance.visibility==='collapse';
    if(element.tagName==='IMG') {
      const width=get('width')||element.getAttribute('width')||'';
      const height=get('height')||element.getAttribute('height')||'';
      const absoluteWidth=/^[\d.]+(?:px|pt)?$/.test(width)?pixels(width,100):Infinity;
      const absoluteHeight=/^[\d.]+(?:px|pt)?$/.test(height)?pixels(height,100):Infinity;
      // Preserve small logos, but never reveal an explicit 1x1 tracking image.
      if(hidden||(absoluteWidth<=1&&absoluteHeight<=1)) {
        element.remove();return;
      }
      const size=element.getAttribute('width')||'';
      if(!/^\d{1,4}$/.test(size)||Number(size)<1||Number(size)>2000)element.removeAttribute('width');
    }
    // Compare against the original solid background, not the dashboard theme.
    // Never infer invisibility over an image/gradient whose colours are unknown.
    // Media rules can enlarge hidden footer text without making it visible.
    const invisibleText=hidden||appearance.fontSize===0||transparent(appearance.color)||
      (!appearance.backgroundImage&&appearance.color===appearance.background);
    for(const child of Array.from(element.childNodes)) {
      if(child instanceof HTMLElement)visit(child,appearance);
      else if(invisibleText&&child.nodeType===Node.TEXT_NODE)child.remove();
    }
  }
  const body=source.querySelector<HTMLElement>('body');
  if(body)visit(body,{color:'#000000',background:'#ffffff',backgroundImage:false,fontSize:16,visibility:'visible'});
  return DOMPurify.sanitize(body?.parentNode?body.innerHTML:'',{
    ALLOWED_TAGS:TAGS,ALLOWED_ATTR:ATTRS,
    ALLOW_DATA_ATTR:false,ALLOW_ARIA_ATTR:false,
  });
}
