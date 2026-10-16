import { useMemo, useState } from 'react';
import { useResource } from './api';
import { ResourceState } from './ui';

function CompleteJob({jobId}: {jobId: string}) {
  const detail = useResource(`/jobs/${jobId}`);
  const content = useMemo(() => detail.data ? JSON.stringify(detail.data, null, 2) : null, [detail.data]);
  return <>
    <ResourceState resource={detail}/>
    {content !== null && <pre>{content}</pre>}
  </>;
}

export function JobDetails({jobId}: {jobId: string}) {
  const [open, setOpen] = useState(false);
  return <details className="inline-details" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>详情</summary>
    {open && <CompleteJob key={jobId} jobId={jobId}/>}
  </details>;
}
