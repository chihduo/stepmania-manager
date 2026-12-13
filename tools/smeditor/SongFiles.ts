// Compiled into the pinned SMEditor in place of its remote URL provider.
// The host materializes both Files before starting the frame.
export class URLFileHandler {
  private file(path: string) {
    const url = new URL(path)
    if (url.href !== new URL(url.pathname.split("/").pop()!, location.href).href) return
    return window.frameElement?.songFiles.get(url.pathname.split("/").pop())
  }

  async hasFile(path: string) {
    return !!this.file(path)
  }

  async getFileHandle(path: string) {
    const file = this.file(path)
    if (file) return { kind: "file", name: file.name, getFile: async () => file }
  }

  async getFileHandleRelativeTo(song: string, name: string) {
    return this.getFileHandle(new URL(name, song).href)
  }

  async getDirectoryFiles() { return [] }
  async getDirectoryFolders() { return [] }
  async removeFile() { throw Error("Use the manager to save chart edits.") }
  async writeFile() { throw Error("Use the manager to save chart edits.") }
}
