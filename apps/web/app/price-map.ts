import type { ISeriesApi, ISeriesPrimitive, IPrimitivePaneView, IPrimitivePaneRenderer, SeriesAttachedParameter, Time } from "lightweight-charts";

export type PricePlan = {side:"buy"|"sell";model:string;source_frame:string;entry:number;stop_loss:number;invalidation:number;targets:{price:number;frame:string;at:number;r?:number}[];rr:number;objective?:{price:number;frame:string;max_r:number;capped:boolean};status:"watch"|"reaction"|"trigger_observed";trigger_at:number|null;reaction_at:number|null;watch_anchor_at?:number;position_from?:number;entry_mode?:"retest"|"next_open";entry_frame?:"M15"|"M5"|"M1";confirmation?:{setup_type?:string;swept_level?:number|null;anchor_level?:number;protected_h4?:number|null;sweep_at?:number;m5_shift_at?:number;m5_shift_level?:number;fvg?:{lower:number;upper:number}}};
export const modelName=(kind?:string)=>({external_retest:"External break retest",external_retest_level:"External break level",liquidity_reclaim:"Liquidity sweep / reclaim",liquidity_level:"Unswept liquidity",target_liquidity:"Directional target liquidity",sweep_watch:"Strong sweep watch",protected_swing:"Protected external swing",external_range:"External range",invalidation_point:"Invalidation point",new_invalidation:"New invalidation",hidden_invalidation:"Hidden invalidation",break_retest:"Break & retest",structure_retest:"Structure retest",reaction:"Structure retest",retest:"Break & retest"} as Record<string,string>)[kind||""]||"Structure watch";
export type Zone = {id:string;side:"buy"|"sell";frame:string;lower:number;upper:number;level:number;at:number;basis_time?:number;sweep_at?:number;touches:number;strength?:string;sweep_class?:"internal"|"external";confirm_level?:number|null;shift_at?:number;kind?:string;plan?:PricePlan|null};
export type ChartMap = {version:number;symbol:string;as_of:number;reference:number|null;source:"ai"|"structure";review_at:number|null;focus:"buy"|"sell"|"both"|"wait";buy:Zone|null;sell:Zone|null;major:Zone[];signature:string};
export const zoneColor=(side:string)=>side==="buy"?"#35c69a":"#f07a84";
export const zoneRange=(z:Zone,fmt:(n:number)=>string)=>z.lower===z.upper?fmt(z.lower):fmt(z.lower)+" – "+fmt(z.upper);

class ZoneRenderer implements IPrimitivePaneRenderer {
  constructor(private series:ISeriesApi<"Candlestick">,private zones:Zone[],private plan:PricePlan|null,private chart?:{timeScale:()=>{timeToCoordinate:(t:Time)=>number|null}}){}
  draw(target:Parameters<IPrimitivePaneRenderer["draw"]>[0]){
    target.useMediaCoordinateSpace(({context:ctx,mediaSize})=>{
      ctx.save();
      for(const z of this.zones){
        const y1=this.series.priceToCoordinate(z.upper),y2=this.series.priceToCoordinate(z.lower);
        if(y1===null||y2===null)continue;
        const top=Math.min(y1,y2),bottom=Math.max(y1,y2);
        if(bottom<0||top>mediaSize.height)continue;
        const clippedTop=Math.max(0,top),clippedBottom=Math.min(mediaSize.height,bottom);
        const color=z.kind==="sweep_watch"?"#edb865":zoneColor(z.side);
        ctx.fillStyle=z.kind==="sweep_watch"?"rgba(237,184,101,.13)":z.side==="buy"?"rgba(53,198,154,0.14)":"rgba(240,122,132,0.14)";
        ctx.fillRect(0,clippedTop,mediaSize.width,Math.max(2,clippedBottom-clippedTop));
        ctx.strokeStyle=color;ctx.globalAlpha=.7;ctx.lineWidth=1;ctx.setLineDash([5,4]);
        for(const y of [top,bottom])if(y>=0&&y<=mediaSize.height){ctx.beginPath();ctx.moveTo(0,y+.5);ctx.lineTo(mediaSize.width,y+.5);ctx.stroke();}
        ctx.globalAlpha=1;ctx.setLineDash([]);
        if(this.plan?.side===z.side&&z.kind!=="sweep_watch")continue;
        const title=(z.kind==="sweep_watch"?(z.sweep_class==="internal"?"INTERNAL SWEEP":"SWEEP WATCH"):z.side==="buy"?"BUY WATCH":"SELL WATCH")+" · "+z.frame;
        ctx.font="600 11px system-ui";const width=ctx.measureText(title).width+14;
        const x=Math.max(5,mediaSize.width-width-8);
        const y=Math.max(2,Math.min(mediaSize.height-22,(clippedTop+clippedBottom)/2-10));
        ctx.fillStyle="#101820";ctx.fillRect(x,y,width,20);
        ctx.fillStyle=color;ctx.fillText(title,x+7,y+14);
      }
      // Compact position-style overlay to the right of price, not a simulated fill.
      if(this.plan?.targets.length){
        const plan=this.plan;
        const entry=this.series.priceToCoordinate(plan.entry),stop=this.series.priceToCoordinate(plan.stop_loss),tp=this.series.priceToCoordinate(plan.targets.at(-1)!.price);
        if(entry!==null&&stop!==null&&tp!==null){
          const from=plan.position_from!=null?this.chart?.timeScale().timeToCoordinate(plan.position_from as Time):undefined;
          // With strict forward plans, never shade the market before publication/entry.
          if(plan.position_from!=null&&from==null){ctx.restore();return}
          const left=from==null?mediaSize.width*.73:Math.max(0,Math.min(mediaSize.width,from)),width=mediaSize.width-left;
          for(const [y,color] of [[tp,"rgba(53,198,154,.18)"],[stop,"rgba(240,122,132,.2)"]] as const){
            const top=Math.max(0,Math.min(entry,y)),bottom=Math.min(mediaSize.height,Math.max(entry,y));
            if(bottom>top){ctx.fillStyle=color;ctx.fillRect(left,top,width,bottom-top);}
          }
        }
      }
      ctx.restore();
    });
  }
}
class ZonePaneView implements IPrimitivePaneView {
  constructor(private owner:ZonePrimitive){}
  zOrder(){return "normal" as const;}
  renderer(){return new ZoneRenderer(this.owner.series,this.owner.zones,this.owner.plan,this.owner.chart);}
}
export class ZonePrimitive implements ISeriesPrimitive<Time> {
  zones:Zone[]=[];
  plan:PricePlan|null=null;
  private update?:()=>void;
  private view=new ZonePaneView(this);
  constructor(readonly series:ISeriesApi<"Candlestick">,readonly chart?:{timeScale:()=>{timeToCoordinate:(t:Time)=>number|null}}){}
  attached(params:SeriesAttachedParameter<Time>){this.update=params.requestUpdate;}
  detached(){this.update=undefined;}
  paneViews(){return [this.view];}
  setZones(zones:Zone[],plan:PricePlan|null=null){this.zones=zones;this.plan=plan;this.update?.();}
}

