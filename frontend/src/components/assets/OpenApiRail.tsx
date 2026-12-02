import type {
  Navigate,
  OpenApiDoc,
  Requirement,
} from '../../types'

interface OpenApiRailProps {
  doc: OpenApiDoc
  requirement?: Requirement
  navigate: Navigate
}

export function OpenApiRail({
  doc,
  requirement,
  navigate,
}: OpenApiRailProps) {
  return (
    <aside className="doc-rail">
      <section className="rail-section">
        <div className="rail-title">关联需求</div>
        {requirement ? (
          <button
            type="button"
            className="rail-requirement"
            onClick={() =>
              navigate({
                module: 'assets',
                assetTab: 'requirements',
                requirementId: requirement.id,
              })
            }
          >
            <span className="mono-id">{requirement.id}</span>
            <strong>{requirement.title}</strong>
            <span className="rail-requirement-version">
              {requirement.version}
            </span>
          </button>
        ) : (
          <p className="rail-empty">该接口尚未关联需求。</p>
        )}
      </section>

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
