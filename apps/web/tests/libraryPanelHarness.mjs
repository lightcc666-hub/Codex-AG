import React from 'react';
import {createRequire} from 'node:module';
import {harness,storage,nodes,text,apiModule,ui} from './libraryGovernanceHarness.mjs';
const require=createRequire(import.meta.url);
export const retrieval=require('../node_modules/.cache/library-governance-ui/LibraryRetrieval.js');
export const lineage=require('../node_modules/.cache/library-governance-ui/LibraryLineage.js');
export {storage,nodes,text,apiModule,ui};
// Keep real useMutation locking and error formatting; replace only notice context.
export function panel(component,props,notices,options={}){
 return harness(props,{...options,component:p=>{const original=React.useContext;
  React.useContext=context=>context===ui.NoticeContext?n=>notices.push(n):original(context);
  try{return component(p);}finally{React.useContext=original;}
 }});
}
export function selectionType(parent){return parent.find(n=>typeof n.type==='function'&&n.type.name==='SearchSelection').type;}
