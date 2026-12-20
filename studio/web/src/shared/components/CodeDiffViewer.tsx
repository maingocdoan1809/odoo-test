export function CodeDiffViewer({
  before,
  after,
}: {
  before: string;
  after: string;
}) {
  return (
    <div className="split">
      <section>
        Trước<pre>{before}</pre>
      </section>
      <section>
        Sau<pre>{after}</pre>
      </section>
    </div>
  );
}
