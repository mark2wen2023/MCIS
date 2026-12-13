import {casePath,getRole,getOperator} from '../api'
import {caseIdentity} from '../cases/identity'
import type {CandidateEdgeReader,EdgeContext,EdgeFrame} from './EdgeSelection'

// Server-maintained association reader: the server verifies version, association state,
// permission and records custody. The client only forwards the saved edge context.
export const serverEdgeReader:CandidateEdgeReader=async(context:EdgeContext):Promise<EdgeFrame>=>{
 const who=caseIdentity()
 const response=await fetch('/api/v1'+casePath('/ecfc/edge-excerpts:read',context.caseId),{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json','X-MCIS-Role':getRole(),'X-MCIS-Operator':encodeURIComponent(getOperator())},body:JSON.stringify({revision:context.revision,digest:context.digest,edgeId:context.edgeId,from:context.from,to:context.to})})
 if(!response.ok||caseIdentity()!==who)throw Error('出处不可用')
 if(!response.headers.get('cache-control')?.includes('no-store'))throw Error('响应头无法核验')
 const raw=await response.json() as Record<string,unknown>
 const c=raw.context as EdgeContext
 return {context:c,locator:raw.locator as string,sourceUtc:(raw.sourceUtc??null) as string|null,excerpt:raw.excerpt as string,
  excerptSha256:raw.excerptSha256 as string,sourceRecordedTime:(raw.sourceRecordedTime??null) as string|null,
  provenance:raw.provenance as EdgeFrame['provenance']}
}
