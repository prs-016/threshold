import { DataFeeds, DataSourcesPanel, VerifyData } from "../components/DataSources";
import useDataSources from "../hooks/useDataSources";

export default function DataSourcesPage() {
  const { sources, dataMode, lastRefresh, ingestRunning, loading, error } = useDataSources();
  return (
    <div className="mx-auto w-full max-w-7xl p-6 md:p-8">
      <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">About the data</div>
      <h1 className="mt-2 text-3xl font-bold text-white">Data sources</h1>
      <p className="mt-3 max-w-3xl text-sm text-grey-mid">
        Every score, signal and charity on THRESHOLD comes from the public sources below. Each row shows when the source
        last answered, how many rows it gave us, and a link to the provider so you can check the data yourself. A region
        shows &quot;No data&quot; where none of these sources measures it.
      </p>
      <div className="mt-6">
        <DataSourcesPanel
          sources={sources}
          dataMode={dataMode}
          lastRefresh={lastRefresh}
          ingestRunning={ingestRunning}
          loading={loading}
          error={error}
        />
      </div>
      <div className="mt-6">
        <DataFeeds />
      </div>
      <div className="mt-6">
        <VerifyData />
      </div>
    </div>
  );
}
