import type { OpenApiDoc } from '../../types'

interface OpenApiRailProps {
  doc: OpenApiDoc
}

export function OpenApiRail({ doc }: OpenApiRailProps) {
  return (
    <aside className="doc-rail">
      <section className="rail-section">
        <div className="rail-title">契约信息</div>
        <dl className="meta-list">
          <div>
            <dt>文档</dt>
            <dd>{doc.title}</dd>
          </div>
          <div>
            <dt>版本</dt>
            <dd>{doc.version}</dd>
          </div>
          <div>
            <dt>契约服务器地址</dt>
            <dd className="mono-strong">{doc.baseUrl}</dd>
          </div>
        </dl>
      </section>
    </aside>
  )
}
