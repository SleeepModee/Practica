"""Independent reconciliation of the published payment aggregates with pandas."""
import argparse
import csv
import json
import zipfile
from pathlib import Path
import pandas as pd

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--input',type=Path,default=Path(__file__).resolve().parents[2])
p.add_argument('--output',type=Path,default=Path(__file__).resolve().parent)
a=p.parse_args();root=a.input;out=a.output
m=json.loads((out/'metrics.json').read_text(encoding='utf-8'))
def read(name,columns):
    with (root/'db_structure'/f'{name}.csv').open(encoding='utf-8-sig',newline='') as f:names=next(csv.reader(f,delimiter=';'))
    return pd.read_csv(root/f'{name}.csv',sep=';',header=None,names=names,usecols=columns,dtype=str,keep_default_na=False)
o=read('orders',['id','user_id','amount','status','trial','created_at','updated_at'])
t=read('transactions',['order_id','status'])
o['created_at']=pd.to_datetime(o['created_at'],format='mixed')
o['updated_at']=pd.to_datetime(o['updated_at'],format='mixed')
o['positive']=pd.to_numeric(o['amount'])>0
confirmed_ids=set(t.loc[t.status.eq('completed'),'order_id'])
paid=o[o.status.eq('paid') & o.positive & o.id.isin(confirmed_ids)]
trial=paid[paid.trial.eq('t')].sort_values(['updated_at','id']).drop_duplicates('user_id').set_index('user_id')
full=paid[paid.trial.eq('f')].sort_values(['updated_at','id']).drop_duplicates('user_id').set_index('user_id')
assert len(paid)==m['payments']['confirmed_orders']
assert len(trial)==m['payments']['unique_trial_accounts'] and len(full)==m['payments']['unique_full_buyers']
u=read('users',['id','created_at','trial_used_at']).set_index('id')
u['created_at']=pd.to_datetime(u.created_at,format='mixed')
u['trial_used_at']=pd.to_datetime(u.trial_used_at.replace('',pd.NA),format='mixed',utc=True).dt.tz_localize(None)
b=full[['updated_at']].join(trial[['updated_at']].rename(columns={'updated_at':'trial_at'})).join(u)
b['paid_trial_before']=b.trial_at.le(b.updated_at)
b['marker_before']=b.trial_used_at.le(b.updated_at)
no_trial=~b.paid_trial_before & ~b.marker_before
assert int(no_trial.sum())==m['buyer_paths']['counts']['no_recorded_trial_before']
clean=b.created_at.ge(pd.Timestamp('2025-06-01')) & b.updated_at.ge(b.created_at)
assert int((no_trial & clean).sum())==m['buyer_paths']['sensitivity_cohort_counts']['no_recorded_trial_before']
assert int(clean.sum())==sum(m['buyer_paths']['sensitivity_cohort_counts'].values())
cutoff=o.updated_at.max()
c=trial[['updated_at']].rename(columns={'updated_at':'trial_at'}).join(full[['updated_at']].rename(columns={'updated_at':'full_at'}))
c=c[c.trial_at.le(cutoff-pd.Timedelta(days=30)) & ~c.full_at.lt(c.trial_at)]
for row in m['trial_conversion']['mature30_same_cohort_windows']:
    n=c.full_at.le(c.trial_at+pd.Timedelta(days=row['WindowDays'])).sum()
    assert len(c)==row['EligibleAccounts'] and int(n)==row['ConvertedAccounts']
lag=(c.full_at-c.trial_at).dt.total_seconds()/86400
assert int((lag.ge(3)&lag.lt(4)).sum())==m['trial_conversion']['mature30_lag_bins']['3-<4']
first=o[o.trial.eq('f') & o.positive].sort_values(['created_at','id']).drop_duplicates('user_id').set_index('user_id')
f=first[first.status.eq('failed')][['updated_at']].rename(columns={'updated_at':'failure_at'}).join(full[['updated_at']].rename(columns={'updated_at':'full_at'}))
f=f[f.failure_at.le(cutoff-pd.Timedelta(days=7)) & ~f.full_at.lt(f.failure_at)]
n=int((f.full_at.ge(f.failure_at) & f.full_at.le(f.failure_at+pd.Timedelta(days=7))).sum())
published=next(r for r in m['payment_recovery']['mature7_first_order_groups'] if r['FirstOrderFinalStatus']=='failed')
assert len(f)==published['EligibleAccounts'] and n==published['FullBuyers7Days']
log=json.loads((out/'log_metrics.json').read_text(encoding='utf-8')) if (out/'log_metrics.json').exists() else None
if log:
    with zipfile.ZipFile(root/'logs.zip') as archive:
        account_ids={x.filename.split('/')[-2] for x in archive.infolist() if x.filename.endswith('.zip')}
    assert len(account_ids)==log['archive_accounts']==787
    assert account_ids<=set(u.index)
    events={r['Event']:r for r in log['events']}
    assert sum(v['UniqueEvents'] for k,v in events.items() if k.startswith('WS_failure_'))==events['WS_connect_failed']['UniqueEvents']
    assert all(r['IncidentAccounts']<=log['archive_accounts'] for r in log['events'])
    assert log['scope']['application_files']==log['scope']['unique_application_files']+log['scope']['duplicate_application_files']
verification={'method':'Independent pandas reconstruction from supplied source CSVs; no imports from analyze_case3.py.',
    'confirmed_payments':len(paid),'full_buyers':len(full),'no_recorded_prior_trial':int(no_trial.sum()),
    'sensitivity_buyers':int(clean.sum()),'sensitivity_no_trial':int((no_trial & clean).sum()),
    'mature30_trial_accounts':len(c),'failed_at_risk_accounts':len(f),'first_full_payments_within7days_after_failure':n,
    'all_assertions_passed':True,'log_aggregate_invariants_checked':bool(log),
    'incident_folders_matched_to_existing_accounts':len(account_ids) if log else None}
(out/'validation.json').write_text(json.dumps(verification,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(verification,ensure_ascii=False,indent=2))
