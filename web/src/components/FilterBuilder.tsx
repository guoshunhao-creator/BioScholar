import type { FilterField, SearchFilter } from '../types'

/** 一行筛选条件；id 仅用于页面区分各行 */
export type FilterRow = SearchFilter & { id: number }

const FIELDS: Record<FilterField, { label: string; placeholder: string }> = {
  journal: { label: '期刊/杂志', placeholder: '如: Nature Medicine' },
  author: { label: '作者', placeholder: '英文名，如: Wei Zhang' },
  affiliation: { label: '学校/机构', placeholder: '如: Peking University' },
  type: { label: '文献类型', placeholder: '' },
  title: { label: '标题包含', placeholder: '英文词或短语' },
  keyword: { label: '摘要包含', placeholder: '标题或摘要中的英文词' },
  exclude: { label: '排除', placeholder: '不想看到的英文词' },
  free: { label: '免费全文', placeholder: '' },
}

const ARTICLE_TYPES: Record<string, string> = {
  review: '综述',
  systematic_review: '系统综述',
  meta_analysis: '荟萃分析',
  clinical_trial: '临床试验',
  rct: '随机对照试验',
  guideline: '指南',
  case_report: '病例报告',
}

const COMMON_JOURNALS = [
  'Nature', 'Science', 'Cell', 'New England Journal of Medicine', 'Lancet', 'JAMA', 'BMJ',
  'Nature Medicine', 'Nature Biotechnology', 'Nature Genetics', 'Nature Immunology',
  'Nature Methods', 'Nature Cancer', 'Nature Communications', 'Cancer Cell', 'Immunity',
  'Cell Metabolism', 'Molecular Cell', 'Neuron', 'Cell Reports', 'Lancet Oncology',
  'Journal of Clinical Oncology', 'Cancer Discovery', 'Science Translational Medicine',
  'Science Immunology', 'Science Advances', 'Nucleic Acids Research', 'PNAS', 'eLife',
]

const YEAR_PRESETS = [1, 2, 3, 5, 10]

/** 若干年前的今天；years 为 0 时即今天 */
function yearsAgo(years: number): string {
  const d = new Date()
  d.setFullYear(d.getFullYear() - years)
  return d.toISOString().slice(0, 10)
}

const initialValue = (field: FilterField) =>
  field === 'type' ? 'review' : field === 'free' ? '1' : ''

interface Props {
  filters: FilterRow[]
  onChange: (filters: FilterRow[]) => void
  dateFrom: string
  dateTo: string
  onDateChange: (from: string, to: string) => void
  disabled: boolean
}

/** 检索筛选条件：可添加多条，在下次检索时生效 */
export default function FilterBuilder({ filters, onChange, dateFrom, dateTo, onDateChange, disabled }: Props) {
  const hasDate = Boolean(dateFrom || dateTo)
  const preset = dateTo && dateTo !== yearsAgo(0)
    ? undefined
    : YEAR_PRESETS.find(y => yearsAgo(y) === dateFrom)

  const addRow = () => {
    const id = Math.max(0, ...filters.map(f => f.id)) + 1
    onChange([...filters, { id, field: 'journal', value: '' }])
  }
  const removeRow = (id: number) => onChange(filters.filter(f => f.id !== id))
  const changeField = (id: number, field: string) => {
    if (field === 'date') {
      removeRow(id)
      onDateChange(yearsAgo(5), yearsAgo(0))
      return
    }
    const next = field as FilterField
    onChange(filters.map(f => f.id === id ? { id, field: next, value: initialValue(next) } : f))
  }
  const changeValue = (id: number, value: string) =>
    onChange(filters.map(f => f.id === id ? { ...f, value } : f))

  return (
    <div className="filter-builder">
      {hasDate && (
        <div className="search-filter-row">
          <span className="filter-field-name">发表时间</span>
          <select
            className="filter-value"
            aria-label="时间范围"
            value={preset ?? 'custom'}
            onChange={e => {
              if (e.target.value !== 'custom') onDateChange(yearsAgo(Number(e.target.value)), yearsAgo(0))
            }}
            disabled={disabled}
          >
            {YEAR_PRESETS.map(y => <option key={y} value={y}>近 {y} 年</option>)}
            <option value="custom">自定义（改下方日期）</option>
          </select>
          <button
            className="filter-remove"
            onClick={() => onDateChange('', '')}
            disabled={disabled}
            title="删除，不限发表时间"
            aria-label="删除发表时间条件"
          >
            ×
          </button>
          <div className="filter-dates">
            <input
              type="date"
              aria-label="起始日期"
              value={dateFrom}
              onChange={e => onDateChange(e.target.value, dateTo)}
              disabled={disabled}
            />
            至
            <input
              type="date"
              aria-label="截止日期"
              value={dateTo}
              onChange={e => onDateChange(dateFrom, e.target.value)}
              disabled={disabled}
            />
          </div>
        </div>
      )}

      {filters.map(f => (
        <div className="search-filter-row" key={f.id}>
          <select
            className="filter-field-name"
            aria-label="条件类型"
            value={f.field}
            onChange={e => changeField(f.id, e.target.value)}
            disabled={disabled}
          >
            {!hasDate && <option value="date">发表时间</option>}
            {Object.entries(FIELDS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
          {f.field === 'type' ? (
            <select
              className="filter-value"
              aria-label="文献类型"
              value={f.value}
              onChange={e => changeValue(f.id, e.target.value)}
              disabled={disabled}
            >
              {Object.entries(ARTICLE_TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          ) : f.field === 'free' ? (
            <span className="filter-value">只看可免费阅读全文的</span>
          ) : (
            <input
              className="filter-value"
              aria-label={FIELDS[f.field].label}
              value={f.value}
              onChange={e => changeValue(f.id, e.target.value)}
              placeholder={FIELDS[f.field].placeholder}
              list={f.field === 'journal' ? 'common-journals' : undefined}
              disabled={disabled}
            />
          )}
          <button
            className="filter-remove"
            onClick={() => removeRow(f.id)}
            disabled={disabled}
            title="删除此条件"
            aria-label="删除此条件"
          >
            ×
          </button>
        </div>
      ))}

      <datalist id="common-journals">
        {COMMON_JOURNALS.map(j => <option key={j} value={j} />)}
      </datalist>

      <button
        className="filter-add"
        onClick={addRow}
        disabled={disabled}
        title="同类条件满足任一即可，不同类条件需同时满足；“标题包含”“摘要包含”每条都须满足"
      >
        + 添加筛选条件
      </button>
    </div>
  )
}
