import React, { useEffect, useState } from 'react';
import { request } from './client';
import './usage.css';

const number = value => Number(value).toLocaleString('zh-CN');
const amount = value => Number(value).toLocaleString('zh-CN', {
  style: 'currency', currency: 'CNY', maximumFractionDigits: 8,
});
const memory = bytes => bytes < 1048576
  ? number(Math.ceil(bytes / 1024)) + ' KB'
  : (bytes / 1048576).toFixed(2) + ' MB';

function RateEditor({ item, onCancel, onSaved }) {
  const speech = item.kind === 'speech';
  const [input, setInput] = useState(item.input ?? '');
  const [output, setOutput] = useState(item.output ?? '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  async function save(event) {
    event.preventDefault();
    setSaving(true);
    try {
      const body = {
        provider: item.provider, kind: item.kind, revision: item.revision,
        input: input || null, output: speech ? null : output || null,
      };
      await request('usage/rate', { method: 'PUT', body: JSON.stringify(body) });
      onSaved();
    } catch (err) {
      setError(err.message);
      setSaving(false);
    }
  }
  const fields = { type: 'number', min: 0, max: 10000000, step: '0.000001', disabled: saving };
  return <form className="usageRate" onSubmit={save}>
    <p>按实际套餐填写人民币单价。免费填 0，留空可取消计价。修改后会重新估算所选期间的用量。</p>
    <label>{speech ? '元 / 万字符' : '输入（元 / 百万 Token）'}
      <input {...fields} value={input} onChange={e => setInput(e.target.value)} />
    </label>
    {!speech && <label>输出（元 / 百万 Token）
      <input {...fields} value={output} onChange={e => setOutput(e.target.value)} />
    </label>}
    <button type="submit" className="btn" disabled={saving}>保存单价</button>
    <button type="button" className="textbtn" onClick={onCancel} disabled={saving}>取消</button>
    {error && <p role="alert">{error}</p>}
  </form>;
}

function Provider({item, onSaved}) {
  const [edit, setEdit] = useState(false);
  const speech = item.kind === 'speech';
  let rate = '待设置单价';
  if (speech && item.input != null) rate = item.input + ' 元 / 万字符';
  if (!speech && item.input != null && item.output != null) {
    rate = '每百万 Token 输入 ' + item.input + ' 元、输出 ' + item.output + ' 元';
  }
  return <section className="usageProvider">
    <div>
      <h3>{item.provider}</h3>
      <p>{number(item.calls)} 次{speech ? '合成' : '调用'}，失败 {number(item.failed)} 次</p>
      <p>{speech ? number(item.units_in) + ' 字符 · 约 ' + number(Math.round(item.audio_ms / 1000)) + ' 秒'
        : '输入 ' + number(item.units_in) + ' / 输出 ' + number(item.units_out) + ' Token'}</p>
      {item.unknown > 0 && <p className="usageMissing">{number(item.unknown)} 次缺少完整用量，已从估算中排除</p>}
    </div>
    <div>
      <strong>{item.cost == null ? '—' : amount(item.cost)}</strong>
      <p>{rate}</p>
      {!edit && <button type="button" className="textbtn" onClick={() => setEdit(true)}>设置单价</button>}
    </div>
    {edit && <RateEditor item={item} onCancel={() => setEdit(false)}
      onSaved={() => { setEdit(false); onSaved(); }} />}
  </section>;
}

export default function Usage({ refreshKey }) {
  const [size, setSize] = useState(30);
  const [revision, setRevision] = useState(0);
  const [data, setData] = useState(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    setError('');
    request('usage?size=' + size, { signal: controller.signal }).then(next => {
      if (!controller.signal.aborted) setData(next);
    }).catch(err => {
      if (!controller.signal.aborted) setError(err.message);
    });
    return () => controller.abort();
  }, [size, refreshKey, revision]);
  const priced = data?.items.filter(row => row.cost != null) || [];
  const partial = data?.items.some(row => row.unknown || (row.calls > row.failed && row.cost == null));
  const subtotal = priced.reduce((sum, row) => sum + Number(row.cost), 0);
  return <div className="usageView">
    <div className="panel">
      <div className="boxHead">
        <h2>服务用量</h2>
        <select value={size} aria-label="用量统计范围" onChange={e => {
          setSize(Number(e.target.value)); setNotice(''); setData(null);
        }}>
          {[7, 30, 90].map(days => <option key={days} value={days}>近 {days} 天</option>)}
        </select>
      </div>
      {error && <p role="alert">{error} <button className="textbtn" onClick={() => setRevision(r => r+1)}>重试</button></p>}
      {!data && !error && <p role="status">正在读取用量…</p>}
      {data && <>
        <div className="usageSummary">
          <div><p>{partial ? '已计价部分估算' : '费用估算'}</p>
            <strong>{priced.length ? amount(subtotal) : '暂无计价数据'}</strong></div>
          <p>{data.start} 至 {data.end}，从 {data.started.replace('T',' ')} 开始采集。<br/>
            模型按返回的用量和当前单价估算，语音按成功生成的字符计量，缓存复用免计。实际结算以服务商账单为准。</p>
        </div>
        {notice && <p role="status">{notice}</p>}
        {data.items.map(item => <Provider key={item.kind + ':' + item.provider} item={item}
          onSaved={() => { setNotice('单价已保存'); setRevision(r => r+1); }}/>)}
      </>}
    </div>
    {data && <div className="panel">
      <h2>当前存储</h2>
      <p>学习库 {memory(data.dbBytes)}，其中课程资料共 {number(data.materials)} 条，正文占 {memory(data.materialBytes)}。</p>
    </div>}
    {data && <div className="panel">
      <h2>每日明细</h2>
      {!data.daily.length ? <p className="blank">所选期间还没有模型或语音用量。</p> :
        <div className="usageTable" tabIndex={0} role="region" aria-label="每日用量">
          <table><thead><tr><th>日期</th><th>服务</th><th>次数</th><th>失败</th><th>用量</th></tr></thead>
            <tbody>{data.daily.map(row => <tr key={[row.day,row.kind,row.provider].join(':')}>
              <td>{row.day}</td><td>{row.provider}</td><td>{row.calls}</td><td>{row.failed}</td>
              <td>{row.kind === 'speech' ? number(row.units_in) + ' 字符'
                : number(row.units_in + row.units_out) + ' Token'}{row.unknown > 0 && '（缺 ' + row.unknown + ' 次）'}</td>
            </tr>)}</tbody>
          </table>
        </div>}
    </div>}
  </div>;
}
