// Only this worker can download model files. Questions and graph facts stay in memory.
const runtime = '/runtime/3.8.1/'
let model
async function load() {
  const {env, pipeline} = await import(runtime + 'transformers.min.js')
  env.allowLocalModels = false
  env.backends.onnx.wasm.wasmPaths = self.location.origin + runtime
  env.backends.onnx.wasm.numThreads = 1
  return pipeline('question-answering', 'Xenova/distilbert-base-cased-distilled-squad', {
    revision:'bdbb0a5e9c617c3c7ea9f3cbaf2be3ad871bcd7d', device:'wasm', dtype:'q8',
    progress_callback:event => {
      if (event.status === 'progress' && event.file.endsWith('.onnx') && event.total)
        self.postMessage({progress:Math.floor(100*event.loaded/event.total)})
    },
  })
}
self.onmessage = async ({data}) => {
  try {
    model ??= await load()
    const {answer, score} = await model(data.question, data.context)
    self.postMessage({answer, score})
  } catch {
    self.postMessage({error:true})
  }
}
