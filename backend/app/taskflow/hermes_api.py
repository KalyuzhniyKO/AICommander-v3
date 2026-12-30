"""Real planning contract over the same lifecycle/tables, separate from frozen v1."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException

from backend.app.budgets.runtime import RuntimeSpend, SpendDenied
from backend.app.storage.repositories import Repository
from .hermes import HermesDirector
from .models import HermesCreateRun, HermesRunSnapshot, Command, OwnerDecision, OperationSnapshot
from .service import Taskflow, FlowError
from . import revisions
from ..budgets.ledger import BudgetError


class AutoCommand(Command):
    action: Literal['start', 'step']


class FreePlanningSpend(RuntimeSpend):
    """Use the standard verified route and never admit a nonzero tariff."""

    def route(self, provider, model, role, base_url):
        policy, route = super().route(provider, model, role, base_url)
        caps = route.max_input_tokens, route.max_output_tokens
        if route.reported_cost_unit != "usd" or route.tariff.quote(*caps) or (route.upstream_tariff and route.upstream_tariff.quote(*caps)):
            raise SpendDenied('auto_requires_verified_free_route')
        return policy, route


def _verify_step_cost(repo, snapshot):
    if snapshot.status not in {'running', 'awaiting_owner'} or not snapshot.artifacts:
        return
    try:
        revisions.verify_cost(repo.conn,snapshot.artifacts[-1],snapshot)
    except FlowError:
        raise HTTPException(409, detail={'code':'auto_cost_unconfirmed',
            'message':'Автоплан остановлен: нулевая стоимость последнего шага не подтверждена. Результат сохранён.'})


def create_hermes_router(repository_dependency, settings_getter):
    router=APIRouter(prefix='/taskflow/v2',tags=['hermes-planning'])

    def director(repo=None, *, automatic=False):
        settings=settings_getter()
        agent = HermesDirector(settings.hermes,settings.omniroute)
        if repo is not None:
            runtime = FreePlanningSpend if automatic else RuntimeSpend
            agent.spending = runtime(repo.conn,settings)
        return agent

    def invoke(repo, method, *args, automatic=False):
        agent=director(repo, automatic=automatic)
        if method=='create' and not agent.available:
            raise HTTPException(503,detail={'code':'hermes_unavailable','message':'Hermes transport не включён или не настроен на сервере'})
        try:
            if automatic:
                agent=revisions.for_run(repo.conn,agent,args[0])
            return getattr(Taskflow(repo.conn,agent,mode='hermes'),method)(*args)
        except FlowError as exc:
            raise HTTPException(exc.status_code,detail={'code':exc.code,'message':str(exc)}) from None

    @router.get('/capabilities')
    def capabilities():
        agent=director()
        guarded=callable(getattr(agent,'reserve_budget',None)) and callable(getattr(agent,'finish_budget',None))
        return {'configured':agent.available,'director':'hermes','scope':'real_planning_artifacts_only',
                'runtime_budget_guarded':guarded,'owner_controls_version':1,'free_auto_planning_version':1,'owner_revision_version':1,
                'code_executed':False,'qa_verified':False}

    @router.post('/tasks/{task_id}/runs',response_model=HermesRunSnapshot)
    def create(task_id:int,payload:HermesCreateRun,repo:Repository=Depends(repository_dependency)):
        return invoke(repo,'create',task_id,payload)

    @router.get('/tasks/{task_id}/runs',response_model=list[HermesRunSnapshot])
    def list_runs(task_id:int,repo:Repository=Depends(repository_dependency)):
        return invoke(repo,'list_for_task',task_id)

    @router.get('/runs/{run_id}',response_model=HermesRunSnapshot)
    def get(run_id:int,repo:Repository=Depends(repository_dependency)):
        return invoke(repo,'get',run_id)

    @router.get('/runs/{run_id}/operations',response_model=list[OperationSnapshot])
    def operations(run_id:int,repo:Repository=Depends(repository_dependency)):
        return invoke(repo,'list_operations',run_id)

    @router.post('/runs/{run_id}/commands',response_model=HermesRunSnapshot)
    def command(run_id:int,payload:Command,repo:Repository=Depends(repository_dependency)):
        # Reopened revisions retain their input binding and free-only checks.
        if payload.action=='step' and revisions.is_revision(repo.conn,run_id):
            return auto_command(run_id,AutoCommand(**payload.model_dump()),repo)
        return invoke(repo,'apply',run_id,payload)

    @router.post('/runs/{run_id}/revise',response_model=HermesRunSnapshot)
    def revise(run_id:int,payload:dict,repo:Repository=Depends(repository_dependency)):
        if set(payload)!={'expected_version'} or type(payload['expected_version']) is not int:
            raise HTTPException(422,'Expected a saved version')
        try:
            return revisions.create_revision(repo.conn,director(repo,automatic=True),run_id,payload['expected_version'])
        except (FlowError, BudgetError, OSError, ValueError, KeyError, TypeError, RuntimeError):
            raise HTTPException(409,'Revision blocked. Check saved review, route and free quota.') from None

    @router.post('/runs/{run_id}/auto-command',response_model=HermesRunSnapshot)
    def auto_command(run_id:int,payload:AutoCommand,repo:Repository=Depends(repository_dependency)):
        result = invoke(repo,'apply',run_id,payload,automatic=True)
        if payload.action == 'step':
            _verify_step_cost(repo,result)
        return result

    @router.post('/runs/{run_id}/owner-decision',response_model=HermesRunSnapshot)
    def decision(run_id:int,payload:OwnerDecision,repo:Repository=Depends(repository_dependency)):
        return invoke(repo,'apply',run_id,payload)

    @router.post('/runs/{run_id}/inventory')
    def inventory(run_id:int,payload:dict,repo:Repository=Depends(repository_dependency)):
        from ..localrun.control import control
        from subprocess import SubprocessError
        if (set(payload) != {'action','expected'} or not isinstance(payload['expected'],str)
                or payload['action'] not in ('status','propose','qa','draft','ci')):
            raise HTTPException(422,'Invalid inventory command')
        try:
            return control(Taskflow(repo.conn,mode='hermes'),run_id,payload['action'],payload['expected'])
        except (OSError,ValueError,KeyError,RuntimeError,TypeError,SubprocessError,FlowError):
            raise HTTPException(409,'Inventory pilot blocked. Check approval and saved evidence.') from None

    return router
