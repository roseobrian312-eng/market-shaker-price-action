import type { ISeriesApi, ISeriesPrimitive, IPrimitivePaneView, IPrimitivePaneRenderer, SeriesAttachedParameter, Time } from "lightweight-charts";

export type Zone = {id:string;side:"buy"|"sell";frame:string;lower:number;upper:number;level:number;at:number;touches:number};
export type ChartMap = {version:number;symbol:string;as_of:number;reference:number|null;source:"ai"|"structure";review_at:number|null;focus:"buy"|"sell"|"both"|"wait";buy:Zone|null;sell:Zone|null;major:Zone[];signature:string};
export const zoneColor=(side:string)=>side==="buy"?"#35c69a":"#f07a84";
export const zoneRange=(z:Zone,fmt:(n:number)=>string)=>z.lower===z.upper?fmt(z.lower):fmt(z.lower)+" – "+fmt(z.upper);

class ZoneRenderer implements IPrimitivePaneRenderer {
  constructor(private series:ISeriesApi<"Candlestick">,private zones:Zone[]){}
  draw(target:Parameters<IPrimitivePaneRenderer["draw"]>[0]){
    target.useMediaCoordinateSpace(({context:ctx,mediaSize})=>{
      ctx.save();
      for(const z of this.zones){
        const y1=this.series.priceToCoordinate(z.upper),y2=this.series.priceToCoordinate(z.lower);
        if(y1===null||y2===null)continue;
        const top=Math.min(y1,y2),bottom=Math.max(y1,y2);
        if(bottom<0||top>mediaSize.height)continue;
        const clippedTop=Math.max(0,top),clippedBottom=Math.min(mediaSize.height,bottom);
        const color=zoneColor(z.side);
        ctx.fillStyle=z.side==="buy"?"rgba(53,198,154,0.14)":"rgba(240,122,132,0.14)";
        ctx.fillRect(0,clippedTop,mediaSize.width,Math.max(2,clippedBottom-clippedTop));
        ctx.strokeStyle=color;ctx.globalAlpha=.7;ctx.lineWidth=1;ctx.setLineDash([5,4]);
        for(const y of [top,bottom])if(y>=0&&y<=mediaSize.height){ctx.beginPath();ctx.moveTo(0,y+.5);ctx.lineTo(mediaSize.width,y+.5);ctx.stroke();}
        ctx.globalAlpha=1;ctx.setLineDash([]);
        const title=(z.side==="buy"?"BUY WATCH":"SELL WATCH")+" · "+z.frame;
        ctx.font="600 11px system-ui";const width=ctx.measureText(title).width+14;
        const x=Math.max(5,mediaSize.width-width-8);
        const y=Math.max(2,Math.min(mediaSize.height-22,(clippedTop+clippedBottom)/2-10));
        ctx.fillStyle="#101820";ctx.fillRect(x,y,width,20);
        ctx.fillStyle=color;ctx.fillText(title,x+7,y+14);
      }
      ctx.restore();
    });
  }
}
class ZonePaneView implements IPrimitivePaneView {
  constructor(private owner:ZonePrimitive){}
  zOrder(){return "normal" as const;}
  renderer(){return new ZoneRenderer(this.owner.series,this.owner.zones);}
}
export class ZonePrimitive implements ISeriesPrimitive<Time> {
  zones:Zone[]=[];
  private update?:()=>void;
  private view=new ZonePaneView(this);
  constructor(readonly series:ISeriesApi<"Candlestick">){}
  attached(params:SeriesAttachedParameter<Time>){this.update=params.requestUpdate;}
  detached(){this.update=undefined;}
  paneViews(){return [this.view];}
  setZones(zones:Zone[]){this.zones=zones;this.update?.();}
}
