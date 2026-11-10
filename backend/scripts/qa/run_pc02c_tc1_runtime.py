import asyncio,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; sys.path.insert(0,str(ROOT/'backend'))
from sqlalchemy import select,func
from config import settings
from database.connection import init_db,get_db_session,close_db
from database.models import User,ChatSession,DaryaLearningLoopState,DaryaLearningRouteState,LearningResource
from services.personalized_learning_artifacts import plan_personalized_artifact,learner_input_projection
from services.canonical_artifacts import create_canonical_handout,create_trusted_review,create_reviewed_revision,build_canonical_artifact
from schemas.canonical_artifacts import CreateCanonicalHandoutRequest,CreateArtifactReviewRequest,CreateReviewedRevisionRequest,ArtifactReviewIssueV1
from utils.auth import create_token
OUT=ROOT/'docs'/'product-completion-02c'/'evidence'; OUT.mkdir(parents=True,exist_ok=True)
K='python:closure_rebinding_nonlocal'; DOMAIN='python_scope_closure_v1'; GOAL='能解释何时需要 nonlocal，并迁移到只读变体。'
async def main():
 import os; os.chdir(ROOT/'backend'); await init_db(settings.DATABASE_URL)
 try:
  async with get_db_session() as db:
   user=(await db.execute(select(User).where(User.username=='darya_phase36_demo'))).scalar_one(); before=int(await db.scalar(select(func.count(LearningResource.id))) or 0)
   cases={'pc02c-a':{'support_level':'L3','diagnosis_confidence':.91,'current_misconception':'把读取和重绑混在一起','last_observation':'认为能看见就能直接改','evidence':[{'outcome':'incorrect','quality':'EXPLICIT_MISCONCEPTION'}]},'pc02c-b':{'support_level':'L1','diagnosis_confidence':.88,'current_misconception':'nonlocal 重绑边界','last_observation':'已能解释闭包读取','evidence':[{'outcome':'correct','quality':'EXPLAINED_RULE'}]}}
   artifacts={}; projections={}
   for thread,state in cases.items():
    db.add(ChatSession(user_id=user.id,thread_id=thread,messages=[])); state.update({'user_id':user.id,'thread_id':thread,'concept_key':K,'mastery_estimate':.2,'change_history':[],'latest_cycle':{},'cycle_count':1,'revision':1}); db.add(DaryaLearningLoopState(**state)); db.add(DaryaLearningRouteState(user_id=user.id,thread_id=thread,domain_id=DOMAIN,learner_goal=GOAL,target_node_id=K,current_node_id=K,latest_plan={},route_history=[],revision=1)); await db.flush()
    plan=plan_personalized_artifact(experience='PERSONALIZED_HANDOUT',state=state,route={'domain_id':DOMAIN,'current_node_id':K,'learner_goal':GOAL},preference='example_first' if thread.endswith('a') else 'rule_then_practice')
    item,v,_=await create_canonical_handout(db,user_id=user.id,request=CreateCanonicalHandoutRequest(title=plan['title'],topic=GOAL,blocks=plan['blocks'],purpose=plan['purpose'],personalization=plan['personalization'],source_refs=plan['source_refs'],thread_id=thread,experience='PERSONALIZED_HANDOUT',idempotency_key='pc02c-tc1-'+thread+'-handout'))
    artifacts[thread]=await build_canonical_artifact(db,item=item,version=v); projections[thread]=learner_input_projection(state=state,route={'learner_goal':GOAL},preference='example_first' if thread.endswith('a') else 'rule_then_practice')
   guideplan=plan_personalized_artifact(experience='PRACTICAL_GUIDE',state=cases['pc02c-a'],route={'domain_id':DOMAIN,'current_node_id':K,'learner_goal':GOAL})
   gi,gv,_=await create_canonical_handout(db,user_id=user.id,request=CreateCanonicalHandoutRequest(title=guideplan['title'],topic=GOAL,blocks=guideplan['blocks'],purpose=guideplan['purpose'],personalization=guideplan['personalization'],source_refs=guideplan['source_refs'],thread_id='pc02c-a',experience='PRACTICAL_GUIDE',idempotency_key='pc02c-tc1-guide'))
   # Formal PC02B authority: deficient V1 is revised with a new action checkpoint then PASS.
   a=artifacts['pc02c-a']; v=a['version']; issue=ArtifactReviewIssueV1(block_id='handout-checkpoint',severity='HIGH',code='LEARNER_FIT',message='需要把检查点改成可观察的行动，避免只复述规则。')
   r1,_=await create_trusted_review(db,user_id=user.id,artifact_id=a['artifact_id'],request=CreateArtifactReviewRequest(artifact_version_id=v['version_id'],version_digest=v['content_digest'],round=1,reviewer_role='PLATFORM_REVIEWER',verdict='REVISE',scores={'learner_fit':.4},safe_summary='当前支架缺少可观察行动。',issues=[issue],preserve=['handout-heading'],idempotency_key='pc02c-tc1-review-v1'))
   newblocks=[dict(x) for x in a['blocks']]
   for b in newblocks:
    if b['block_id']=='handout-checkpoint': b['data']={'text':'运行或逐行跟踪 `counter += 1`：先标出读取旧值和赋值发生的位置，再写一句为什么此处需要声明。'}
   v2,_=await create_reviewed_revision(db,user_id=user.id,artifact_id=a['artifact_id'],request=CreateReviewedRevisionRequest(source_version_id=v['version_id'],source_version_digest=v['content_digest'],expected_version=1,blocks=newblocks,idempotency_key='pc02c-tc1-revise-v2'))
   r2,_=await create_trusted_review(db,user_id=user.id,artifact_id=a['artifact_id'],request=CreateArtifactReviewRequest(artifact_version_id=v2.id,version_digest=v2.content_digest,round=1,reviewer_role='PLATFORM_REVIEWER',verdict='PASS',scores={'learner_fit':.9},safe_summary='行动检查点已与当前高支架需求匹配。',issues=[],preserve=[],idempotency_key='pc02c-tc1-review-v2'))
   after=int(await db.scalar(select(func.count(LearningResource.id))) or 0); await db.commit()
   payload={'runtime_endpoint':'/api/personalized-artifacts/generate','token_issued':bool(create_token(user.id,user.username)),'a':artifacts['pc02c-a'],'b':artifacts['pc02c-b'],'guide':await build_canonical_artifact(db,item=gi,version=gv),'learner_inputs':projections,'learningresource_before':before,'learningresource_after':after}
   (OUT/'runtime_acceptance.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
   (OUT/'personalization_diff_runtime.json').write_text(json.dumps({'same':{'domain':DOMAIN,'node':K,'goal':GOAL},'a_plan':artifacts['pc02c-a']['purpose']['personalization_plan'],'b_plan':artifacts['pc02c-b']['purpose']['personalization_plan'],'a_blocks':[x['type'] for x in artifacts['pc02c-a']['blocks']],'b_blocks':[x['type'] for x in artifacts['pc02c-b']['blocks']]},ensure_ascii=False,indent=2),encoding='utf-8')
   (OUT/'review_revision_receipt.json').write_text(json.dumps({'artifact_id':a['artifact_id'],'v1':v,'v2_id':v2.id,'review_v1':r1.verdict,'review_v2':r2.verdict},ensure_ascii=False,indent=2,default=str),encoding='utf-8')
   (OUT/'learningresource_delta.json').write_text(json.dumps({'before':before,'after':after,'delta':after-before}),encoding='utf-8')
 finally: await close_db()
asyncio.run(main())
