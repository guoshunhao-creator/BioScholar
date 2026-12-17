import { useState, useRef } from 'react'
import { authHeaders, searchPdfWithLogs } from '../api'
import type { LogEntry } from '../types'

interface Props {
  source: string
  sourceId: string
  doi: string | null
  pdfFile?: string | null
}

const DOWNLOADABLE = new Set(['pubmed', 'biorxiv'])

export default function DownloadButton({ source, sourceId, doi, pdfFile }: Props) {
  const [status, setStatus] = useState<'idle' | 'loading' | 'error'>('idle')
  const [errorMsg, setErrorMsg] = useState('')
  const [downloaded, setDownloaded] = useState(!!pdfFile)

  // 搜索全文状态
  const [searchStatus, setSearchStatus] = useState<'idle' | 'searching' | 'found' | 'not_found'>('idle')
  const [lastLog, setLastLog] = useState('')
  const [searchResult, setSearchResult] = useState<{
    pdf_url?: string
    found_via?: string
    download_failed?: boolean
  } | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  if (!DOWNLOADABLE.has(source)) return null

  const handleDownload = async () => {
    setStatus('loading')
    setErrorMsg('')

    const params = new URLSearchParams()
    if (source === 'biorxiv' && doi) {
      params.set('doi', doi)
    }
    const qs = params.toString() ? `?${params.toString()}` : ''
    const url = `/api/download/${source}/${sourceId}${qs}`

    try {
      const res = await fetch(url, { headers: authHeaders() })
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: '下载失败' }))
        throw new Error(err.detail || '下载失败')
      }

      const blob = await res.blob()
      const blobUrl = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = blobUrl
      a.download = `${source}_${sourceId}.pdf`
      document.body.appendChild(a)
      a.click()
      document.body.removeChild(a)
      URL.revokeObjectURL(blobUrl)

      setStatus('idle')
      setDownloaded(true)
    } catch (e: any) {
      setStatus('error')
      setErrorMsg(e.message || '下载失败')
    }
  }

  const triggerBrowserDownload = async () => {
    const params = new URLSearchParams()
    if (doi) params.set('doi', doi)
    const qs = params.toString() ? `?${params.toString()}` : ''
    try {
      const res = await fetch(`/api/download/${source}/${sourceId}${qs}`, { headers: authHeaders() })
      if (res.ok) {
        const blob = await res.blob()
        const blobUrl = URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = blobUrl
        a.download = `${source}_${sourceId}.pdf`
        document.body.appendChild(a)
        a.click()
        document.body.removeChild(a)
        URL.revokeObjectURL(blobUrl)
        setDownloaded(true)
      }
    } catch { /* 忽略 */ }
  }

  const handleSearchPdf = async () => {
    if (!doi) return

    const ctrl = new AbortController()
    abortRef.current = ctrl
    setSearchStatus('searching')
    setLastLog('搜索中...')
    setSearchResult(null)

    try {
      const result = await searchPdfWithLogs(
        source,
        sourceId,
        doi,
        (log: LogEntry) => setLastLog(log.message),
        ctrl.signal,
      )

      if (!result || !result.found) {
        setSearchStatus('not_found')
        return
      }

      setSearchResult(result)
      setSearchStatus('found')

      if (!result.download_failed) {
        // 后端已下载成功，通过原有端点获取文件（已缓存）
        setStatus('idle')
        setErrorMsg('')
        await triggerBrowserDownload()
      }
    } catch {
      if (!ctrl.signal.aborted) {
        setSearchStatus('not_found')
      }
    } finally {
      abortRef.current = null
    }
  }

  const handleCancelSearch = () => {
    abortRef.current?.abort()
    abortRef.current = null
    setSearchStatus('idle')
  }

  const showSearchBtn = status === 'error' && doi && searchStatus === 'idle'

  return (
    <span className="download-btn-wrapper">
      <button
        className={`download-btn ${downloaded ? 'download-btn-done' : ''}`}
        onClick={handleDownload}
        disabled={status === 'loading' || searchStatus === 'searching'}
      >
        {status === 'loading'
          ? '下载中...'
          : downloaded
            ? '已下载 (重新下载)'
            : '下载全文'}
      </button>

      {status === 'error' && searchStatus === 'idle' && (
        <span className="download-error">{errorMsg}</span>
      )}

      {showSearchBtn && (
        <button className="search-pdf-btn" onClick={handleSearchPdf}>
          搜索全文
        </button>
      )}

      {searchStatus === 'searching' && (
        <span className="search-pdf-status">
          <span className="search-pdf-spinner" />
          <span className="search-pdf-log">{lastLog}</span>
          <button className="search-pdf-cancel" onClick={handleCancelSearch}>取消</button>
        </span>
      )}

      {searchStatus === 'found' && searchResult?.download_failed && (
        <span className="search-pdf-result">
          <span className="search-pdf-found">
            已通过 Semantic Scholar 找到
          </span>
          <a className="search-pdf-link" href={searchResult.pdf_url} target="_blank" rel="noreferrer">
            手动下载
          </a>
        </span>
      )}

      {searchStatus === 'found' && !searchResult?.download_failed && downloaded && (
        <span className="search-pdf-success">
          已通过 Semantic Scholar 下载
        </span>
      )}

      {searchStatus === 'not_found' && (
        <span className="search-pdf-notfound">未找到开放获取全文</span>
      )}
    </span>
  )
}
