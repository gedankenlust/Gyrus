import SwiftUI
import AppKit

/// One node in the unified source list. A reference type so NSOutlineView keeps
/// stable identity (expansion/selection) across reloads; interned by `id`.
final class SidebarNode: NSObject {
    enum Kind {
        case special(title: String, symbol: String, tint: NSColor)
        case group(title: String, add: GroupAdd)
        case folder(Collection)
        case tag(Tag)
    }
    enum GroupAdd { case folder, tag, none }

    let id: String
    var kind: Kind
    var count: Int
    var children: [SidebarNode]

    init(id: String, kind: Kind, count: Int = 0, children: [SidebarNode] = []) {
        self.id = id; self.kind = kind; self.count = count; self.children = children
    }
}

/// Delete and Forward Delete remove the selected folders or tags.
private final class KeyHandlingOutlineView: NSOutlineView {
    var onDelete: (() -> Void)?

    override func keyDown(with event: NSEvent) {
        if event.specialKey == .delete || event.specialKey == .deleteForward {
            onDelete?()
            return
        }
        super.keyDown(with: event)
    }
}

/// The full sidebar as a native macOS source list (one NSOutlineView), so every
/// row — special items, folders, tags — shares the same selection pill, spacing
/// and native drag. Bridged into SwiftUI.
struct SidebarOutlineView: NSViewRepresentable {
    @Binding var selection: Set<String>
    let store: CollectionStore
    let tagStore: TagStore
    let bookmarkStore: BookmarkStore
    var onExport: (Collection) -> Void = { _ in }
    var onNewTag: () -> Void = {}
    var onRecolorTag: (Tag) -> Void = { _ in }
    var onRecolorFolder: (Collection) -> Void = { _ in }
    var onDeleteTags: ([Tag]) -> Void = { _ in }
    var onMergeTags: (_ sources: [Tag], _ target: Tag) -> Void = { _, _ in }
    var onError: (Error) -> Void = { _ in }
    /// Height of the footer drawn over the bottom of the list.
    var bottomInset: CGFloat = 0
    /// Which rows this view shows. The sidebar keeps All Bookmarks, Trash and
    /// the other filters in a fixed `.pinned` view above a scrolling `.library`
    /// view of folders and tags.
    var part: Part = .all
    /// Called with the height the rows need, so a `.pinned` view can be sized
    /// to fit without scrolling.
    var onContentHeight: (CGFloat) -> Void = { _ in }

    enum Part { case all, pinned, library }

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeNSView(context: Context) -> NSScrollView {
        let outline = KeyHandlingOutlineView()
        outline.onDelete = { context.coordinator.deleteSelection() }
        outline.headerView = nil
        // Follows System Settings › Appearance › Sidebar icon size, like Finder
        // and Mail, instead of a fixed 28 pt row.
        outline.rowSizeStyle = .default
        outline.style = .sourceList
        outline.indentationPerLevel = 12
        outline.floatsGroupRows = false
        outline.allowsMultipleSelection = true
        outline.backgroundColor = .clear

        let column = NSTableColumn(identifier: .init("main"))
        column.resizingMask = .autoresizingMask
        outline.addTableColumn(column)
        outline.outlineTableColumn = column

        outline.dataSource = context.coordinator
        outline.delegate = context.coordinator
        outline.menu = context.coordinator.makeMenu()
        outline.registerForDraggedTypes([.string])
        outline.setDraggingSourceOperationMask(.move, forLocal: true)

        context.coordinator.outlineView = outline
        context.coordinator.rebuild()
        outline.reloadData()
        context.coordinator.expandGroups()
        context.coordinator.reportContentHeight()

        let scroll = NSScrollView()
        scroll.documentView = outline
        // The library scrolls when full; the pinned filters always fit.
        scroll.hasVerticalScroller = part != .pinned
        if part == .pinned { scroll.verticalScrollElasticity = .none }
        scroll.drawsBackground = false
        scroll.borderType = .noBorder
        scroll.automaticallyAdjustsContentInsets = false
        applyBottomInset(to: scroll)
        return scroll
    }

    func updateNSView(_ scroll: NSScrollView, context: Context) {
        context.coordinator.parent = self
        applyBottomInset(to: scroll)
        guard !context.coordinator.isDragging else { return }
        context.coordinator.reload()
    }

    /// Room for the footer that floats over the bottom of the list, so the
    /// last row can scroll out from under it.
    private func applyBottomInset(to scroll: NSScrollView) {
        guard scroll.contentInsets.bottom != bottomInset else { return }
        scroll.contentInsets = NSEdgeInsets(top: 0, left: 0, bottom: bottomInset, right: 0)
        scroll.scrollerInsets = NSEdgeInsets(top: 0, left: 0, bottom: bottomInset, right: 0)
    }

    // MARK: - Coordinator

    @MainActor
    final class Coordinator: NSObject, NSOutlineViewDataSource, NSOutlineViewDelegate {
        var parent: SidebarOutlineView
        weak var outlineView: NSOutlineView?
        var isDragging = false
        private var updatingSelection = false

        private var roots: [SidebarNode] = []
        private var interned: [String: SidebarNode] = [:]
        private var collectionsById: [String: Collection] = [:]

        init(_ parent: SidebarOutlineView) { self.parent = parent }

        // MARK: Build model

        @MainActor
        func rebuild() {
            collectionsById.removeAll()
            func indexCollections(_ list: [Collection]) {
                for c in list { collectionsById[c.id] = c; indexCollections(c.children) }
            }
            indexCollections(parent.store.collections)

            var newRoots: [SidebarNode] = []
            newRoots.append(node(id: "__all__",
                                 kind: .special(title: AppSettings.shared.localized("All Bookmarks"), symbol: "bookmark.fill", tint: .controlAccentColor),
                                 count: parent.bookmarkStore.totalBookmarkCount))
            if AppSettings.shared.enableReadStatus && parent.bookmarkStore.unreadBookmarkCount > 0 {
                newRoots.append(node(id: "__unread__",
                                     kind: .special(title: AppSettings.shared.localized("Unread"), symbol: "envelope.badge.fill", tint: .controlAccentColor),
                                     count: parent.bookmarkStore.unreadBookmarkCount))
            }
            if parent.bookmarkStore.deadBookmarkCount > 0 {
                newRoots.append(node(id: "__dead__",
                                     kind: .special(title: AppSettings.shared.localized("Dead Links"), symbol: "exclamationmark.triangle.fill", tint: .systemRed),
                                     count: parent.bookmarkStore.deadBookmarkCount))
            }
            // Trash sits with the other special filters, right after Dead Links
            // and before Folders/Tags — not at the very end of the tree. Tags can
            // grow long (dozens with AI auto-tagging), which would otherwise push
            // Trash out of view and require scrolling past everything to reach it.
            newRoots.append(node(id: "__trash__",
                                 kind: .special(title: AppSettings.shared.localized("Trash"), symbol: "trash", tint: .secondaryLabelColor),
                                 count: parent.bookmarkStore.trashCount))

            let folders = node(id: "group:folders", kind: .group(title: AppSettings.shared.localized("Folders"), add: .folder))
            folders.children = folderNodes(parent.store.collections)
            newRoots.append(folders)

            let tags = node(id: "group:tags", kind: .group(title: AppSettings.shared.localized("Tags"), add: .tag))
            let sortedTags = AppSettings.shared.tagSortMode == "count"
                ? parent.tagStore.tags.sorted {
                    $0.bookmarkCount != $1.bookmarkCount
                        ? $0.bookmarkCount > $1.bookmarkCount
                        : $0.name < $1.name
                }
                : parent.tagStore.tags
            tags.children = sortedTags.map { tag in
                node(id: "tag:\(tag.name)", kind: .tag(tag), count: tag.bookmarkCount)
            }
            newRoots.append(tags)

            switch parent.part {
            case .all: break
            case .pinned: newRoots = newRoots.filter { if case .special = $0.kind { return true }; return false }
            case .library: newRoots = newRoots.filter { if case .special = $0.kind { return false }; return true }
            }
            roots = newRoots
            // Drop interned nodes that no longer exist.
            let live = Set(allIds(newRoots))
            interned = interned.filter { live.contains($0.key) }
        }

        private func folderNodes(_ cols: [Collection]) -> [SidebarNode] {
            cols.map { c in
                let n = node(id: c.id, kind: .folder(c), count: c.bookmarkCount)
                n.children = folderNodes(c.children)
                return n
            }
        }

        /// Intern by id so the same instance is reused (keeps expansion stable),
        /// but refresh its payload each rebuild.
        private func node(id: String, kind: SidebarNode.Kind, count: Int = 0) -> SidebarNode {
            if let existing = interned[id] {
                existing.kind = kind; existing.count = count; existing.children = []
                return existing
            }
            let n = SidebarNode(id: id, kind: kind, count: count)
            interned[id] = n
            return n
        }

        private func allIds(_ nodes: [SidebarNode]) -> [String] {
            nodes.flatMap { [$0.id] + allIds($0.children) }
        }

        // MARK: Data source

        func outlineView(_ ov: NSOutlineView, numberOfChildrenOfItem item: Any?) -> Int {
            (item as? SidebarNode)?.children.count ?? roots.count
        }
        func outlineView(_ ov: NSOutlineView, child index: Int, ofItem item: Any?) -> Any {
            (item as? SidebarNode)?.children[index] ?? roots[index]
        }
        func outlineView(_ ov: NSOutlineView, isItemExpandable item: Any) -> Bool {
            !((item as? SidebarNode)?.children.isEmpty ?? true)
        }
        func outlineView(_ ov: NSOutlineView, isGroupItem item: Any) -> Bool {
            if case .group = (item as? SidebarNode)?.kind { return true }
            return false
        }
        func outlineView(_ ov: NSOutlineView, shouldSelectItem item: Any) -> Bool {
            guard let node = item as? SidebarNode else { return false }
            if case .group = node.kind { return false }
            return true
        }
        /// Tags can be selected together, and folders can be selected together.
        /// A range that mixes the two, or that includes "All Bookmarks", keeps
        /// only the kind that was clicked.
        func outlineView(_ ov: NSOutlineView,
                         selectionIndexesForProposedSelection proposed: IndexSet) -> IndexSet {
            if proposed.count <= 1 { return proposed }
            func kind(_ row: Int) -> SidebarNode.Kind? {
                (ov.item(atRow: row) as? SidebarNode)?.kind
            }
            var tagRows = IndexSet()
            var folderRows = IndexSet()
            for row in proposed {
                switch kind(row) {
                case .tag: tagRows.insert(row)
                case .folder: folderRows.insert(row)
                default: break
                }
            }
            let clicked = (ov.clickedRow >= 0 && proposed.contains(ov.clickedRow)) ? ov.clickedRow : nil
            if let clicked {
                switch kind(clicked) {
                case .folder where folderRows.count >= 2: return folderRows
                case .tag where tagRows.count >= 2: return tagRows
                default: break
                }
            }
            if folderRows.count >= 2 && tagRows.isEmpty { return folderRows }
            if tagRows.count >= 2 && folderRows.isEmpty { return tagRows }
            let row = clicked ?? proposed.first!
            return IndexSet(integer: row)
        }
        /// Hide the disclosure triangle on the FOLDERS/TAGS headers. macOS shows
        /// it on hover at the trailing edge — right where our "+" sits — so users
        /// would click the collapse chevron instead of "Add". These sections are
        /// always expanded, so the control is unnecessary anyway.
        func outlineView(_ ov: NSOutlineView, shouldShowOutlineCellForItem item: Any) -> Bool {
            if case .group = (item as? SidebarNode)?.kind { return false }
            return true
        }
        func outlineView(_ ov: NSOutlineView, shouldCollapseItem item: Any) -> Bool {
            if case .group = (item as? SidebarNode)?.kind { return false }
            return true
        }

        // MARK: Cells

        func outlineView(_ ov: NSOutlineView, viewFor tableColumn: NSTableColumn?, item: Any) -> NSView? {
            guard let n = item as? SidebarNode else { return nil }
            switch n.kind {
            case .group(let title, let add):
                let id = NSUserInterfaceItemIdentifier("Group")
                let cell = (ov.makeView(withIdentifier: id, owner: self) as? GroupCellView) ?? {
                    let c = GroupCellView(); c.identifier = id; return c
                }()
                cell.configure(title: title, showAdd: add != .none, target: self,
                               action: add == .folder ? #selector(addFolderRoot) : #selector(addTag),
                               // Expanding or collapsing only does something when a
                               // folder has subfolders; without any, the arrows were
                               // buttons that did nothing.
                               showFolderControls: add == .folder && n.children.contains { !$0.children.isEmpty },
                               expandAction: #selector(expandAllFolders), collapseAction: #selector(collapseAllFolders))
                return cell
            case .special(let title, let symbol, let tint):
                return itemCell(ov, symbol: symbol, tint: tint, name: title, count: n.count)
            case .folder(let c):
                return itemCell(ov, symbol: "folder.fill", tint: nsColor(hex: c.color), name: c.name, count: n.count)
            case .tag(let t):
                let id = NSUserInterfaceItemIdentifier("Tag")
                let cell = (ov.makeView(withIdentifier: id, owner: self) as? TagCellView) ?? {
                    let c = TagCellView(); c.identifier = id; return c
                }()
                cell.configure(name: t.name, color: nsColor(hex: t.color), count: n.count)
                return cell
            }
        }

        private func itemCell(_ ov: NSOutlineView, symbol: String, tint: NSColor, name: String, count: Int) -> NSView {
            let id = NSUserInterfaceItemIdentifier("Item")
            let cell = (ov.makeView(withIdentifier: id, owner: self) as? ItemCellView) ?? {
                let c = ItemCellView(); c.identifier = id; return c
            }()
            cell.configure(symbol: symbol, tint: tint, name: name, count: count)
            return cell
        }

        // MARK: Selection

        func outlineViewSelectionDidChange(_ notification: Notification) {
            guard !updatingSelection, let ov = outlineView else { return }
            let rows = ov.selectedRowIndexes
            guard !rows.isEmpty else { return }
            // Push the FULL selection into the binding. A single tag/folder drives
            // navigation; a multi-tag selection is carried through too (SidebarView
            // ignores sets with count > 1 for navigation) so it survives reloads.
            let ids = rows.compactMap { (ov.item(atRow: $0) as? SidebarNode)?.id }
            if !ids.isEmpty { parent.selection = Set(ids) }
        }

        private func syncSelection(in ov: NSOutlineView) {
            let wasUpdating = updatingSelection
            updatingSelection = true; defer { updatingSelection = wasUpdating }
            let rows = parent.selection.compactMap { id -> Int? in
                guard let n = interned[id] else { return nil }
                let row = ov.row(forItem: n)
                return row >= 0 ? row : nil
            }
            if rows.isEmpty { ov.deselectAll(nil); return }
            ov.selectRowIndexes(IndexSet(rows), byExtendingSelection: false)
        }

        // MARK: Expansion + height

        private var lastReportedHeight: CGFloat = -1

        /// Tells SwiftUI how tall the rows are, after the current update.
        func reportContentHeight() {
            guard let ov = outlineView else { return }
            let height = ov.numberOfRows > 0 ? ov.rect(ofRow: ov.numberOfRows - 1).maxY : 0
            guard height != lastReportedHeight else { return }
            lastReportedHeight = height
            let report = parent.onContentHeight
            DispatchQueue.main.async { report(height) }
        }

        func expandGroups() {
            guard let ov = outlineView else { return }
            for n in roots { if case .group = n.kind { ov.expandItem(n) } }
        }

        @objc func expandAllFolders() {
            guard let ov = outlineView,
                  let folders = roots.first(where: { $0.id == "group:folders" }) else { return }
            updatingSelection = true
            defer { updatingSelection = false }
            for folder in folders.children { ov.expandItem(folder, expandChildren: true) }
            syncSelection(in: ov)
        }

        @objc func collapseAllFolders() {
            guard let ov = outlineView,
                  let folders = roots.first(where: { $0.id == "group:folders" }) else { return }
            // Collapsing a selected descendant must not navigate to another folder.
            updatingSelection = true
            defer { updatingSelection = false }
            for folder in folders.children { ov.collapseItem(folder, collapseChildren: true) }
            syncSelection(in: ov)
        }

        @MainActor
        func reload() {
            guard let ov = outlineView else { return }
            updatingSelection = true
            defer { updatingSelection = false }
            let expanded = Set(interned.values.filter { ov.isItemExpanded($0) }.map { $0.id })
            rebuild()
            ov.reloadData()
            for id in expanded { if let n = interned[id] { ov.expandItem(n) } }
            expandGroups()
            syncSelection(in: ov)
            reportContentHeight()
        }

        // MARK: Drag & drop (folders only)

        func outlineView(_ ov: NSOutlineView, pasteboardWriterForItem item: Any) -> NSPasteboardWriting? {
            guard let n = item as? SidebarNode, case .folder(let c) = n.kind else { return nil }
            let p = NSPasteboardItem(); p.setString("col:\(c.id)", forType: .string); return p
        }
        func outlineView(_ ov: NSOutlineView, draggingSession session: NSDraggingSession,
                         willBeginAt screenPoint: NSPoint, forItems draggedItems: [Any]) { isDragging = true }
        func outlineView(_ ov: NSOutlineView, draggingSession session: NSDraggingSession,
                         endedAt screenPoint: NSPoint, operation: NSDragOperation) { isDragging = false }

        /// nil = not a valid folder target; otherwise the destination parent id
        /// (nil-wrapped distinction handled by the Bool return).
        private func folderTarget(_ item: Any?) -> (valid: Bool, parentId: String?) {
            guard let n = item as? SidebarNode else { return (false, nil) }
            switch n.kind {
            case .folder(let c): return (true, c.id)
            case .group(_, let add) where add == .folder: return (true, nil) // Folders group → root
            default: return (false, nil)
            }
        }

        func outlineView(_ ov: NSOutlineView, validateDrop info: NSDraggingInfo,
                         proposedItem item: Any?, proposedChildIndex index: Int) -> NSDragOperation {
            guard let str = info.draggingPasteboard.string(forType: .string) else { return [] }
            let target = folderTarget(item)

            if str.hasPrefix("col:") {
                // Folders can only be rearranged among the folders.
                guard parent.part != .pinned, target.valid else { return [] }
                let movedId = String(str.dropFirst(4))
                if movedId == target.parentId { return [] }
                if isDescendant(target.parentId, ofOrEqual: movedId) { return [] }
                return .move
            }
            // Bookmarks: onto a folder row (move), a tag row (assign the tag —
            // .copy, shown as a green plus), or the Trash row (delete).
            if index == NSOutlineViewDropOnItemIndex {
                if case .folder = (item as? SidebarNode)?.kind { return .move }
                if case .tag = (item as? SidebarNode)?.kind { return .copy }
                if (item as? SidebarNode)?.id == "__trash__" { return .move }
            }
            return []
        }

        func outlineView(_ ov: NSOutlineView, acceptDrop info: NSDraggingInfo,
                         item: Any?, childIndex index: Int) -> Bool {
            guard let str = info.draggingPasteboard.string(forType: .string) else { return false }
            let target = folderTarget(item)
            isDragging = false

            if str.hasPrefix("col:") {
                guard target.valid else { return false }
                let movedId = String(str.dropFirst(4))
                let idx = (index == NSOutlineViewDropOnItemIndex) ? -1 : index
                let store = parent.store
                Task { @MainActor in store.moveFolder(movedId, toParent: target.parentId, atIndex: idx); self.reload() }
                return true
            }
            // Drop bookmarks onto the Trash row → move them to the Trash.
            if (item as? SidebarNode)?.id == "__trash__" {
                let ids = Set(str.split(separator: "\n").map(String.init))
                Task { @MainActor in
                    await AppStore.shared.trash.trashBookmarks(ids: ids)
                    self.reload()
                }
                return true
            }

            // Drop bookmarks onto a tag row → assign that tag to all of them.
            if case .tag(let t)? = (item as? SidebarNode)?.kind {
                let ids = Set(str.split(separator: "\n").map(String.init))
                Task { @MainActor in
                    await AppStore.shared.assignTag(t, toBookmarkIds: ids)
                    self.reload()
                }
                return true
            }

            guard case .folder(let c)? = (item as? SidebarNode)?.kind else { return false }
            let ids = Set(str.split(separator: "\n").map(String.init))
            Task { @MainActor in
                // Routes through AppStore so the current bookmark view reloads
                // and the moved bookmarks leave the open folder immediately.
                await AppStore.shared.moveBookmarks(ids: ids, to: c.id)
                self.reload()
            }
            return true
        }

        private func isDescendant(_ ancestorId: String?, ofOrEqual nodeId: String) -> Bool {
            var cursor = ancestorId
            while let c = cursor {
                if c == nodeId { return true }
                cursor = collectionsById[c]?.parentId
            }
            return false
        }

        // MARK: Context menu + actions

        func makeMenu() -> NSMenu { let m = NSMenu(); m.delegate = self; return m }

        private func clickedNode() -> SidebarNode? {
            guard let ov = outlineView, ov.clickedRow >= 0 else { return nil }
            return ov.item(atRow: ov.clickedRow) as? SidebarNode
        }
        private func clickedFolder() -> Collection? {
            if case .folder(let c)? = clickedNode()?.kind { return c }
            return nil
        }
        private func clickedTag() -> Tag? {
            if case .tag(let t)? = clickedNode()?.kind { return t }
            return nil
        }
        private func selectedFolders() -> [Collection] {
            guard let ov = outlineView else { return [] }
            return ov.selectedRowIndexes.compactMap { row in
                guard let n = ov.item(atRow: row) as? SidebarNode,
                      case .folder(let folder) = n.kind else { return nil }
                return folder
            }
        }

        /// Drop a folder when one of its selected parents will already remove it.
        private func topmostFolders(_ folders: [Collection]) -> [Collection] {
            let ids = Set(folders.map(\.id))
            return folders.filter { folder in
                var parent = folder.parentId
                while let current = parent {
                    if ids.contains(current) { return false }
                    parent = collectionsById[current]?.parentId
                }
                return true
            }
        }

        private func selectedTags() -> [Tag] {
            guard let ov = outlineView else { return [] }
            return ov.selectedRowIndexes.compactMap { row in
                guard let n = ov.item(atRow: row) as? SidebarNode,
                      case .tag(let t) = n.kind else { return nil }
                return t
            }
        }

        /// Localize AppKit-facing strings (NSMenu, NSAlert) against the string
        /// catalog — plain literals in menu items / alerts stay English otherwise.
        private func loc(_ v: String.LocalizationValue) -> String {
            AppSettings.shared.localized(v)
        }

        /// Run a user-triggered mutation and surface a failure instead of
        /// swallowing it — a silently failed rename/delete leaves the sidebar
        /// looking out of sync with no explanation.
        private func perform(_ op: @escaping @MainActor () async throws -> Void) {
            let onError = parent.onError
            Task { @MainActor in
                do { try await op() } catch { onError(error) }
            }
        }

        @objc func addFolderRoot() {
            if let name = promptText(loc("New Folder"), initial: "") {
                let store = parent.store
                perform { try await store.createCollection(name: name, parentId: nil) }
            }
        }
        @objc func addTag() { parent.onNewTag() }

        @objc private func newSubfolder() {
            guard let c = clickedFolder() else { return }
            if let name = promptText(loc("New Subfolder"), initial: "") {
                let store = parent.store
                perform { try await store.createCollection(name: name, parentId: c.id) }
            }
        }
        @objc private func renameFolder() {
            guard let c = clickedFolder() else { return }
            if let name = promptText(loc("Rename Folder"), initial: c.name), name != c.name {
                let store = parent.store
                perform { try await store.renameCollection(c.id, newName: name) }
            }
        }
        @objc private func moveFolderToRoot() {
            guard let c = clickedFolder() else { return }
            let store = parent.store
            perform { try await store.moveCollection(c.id, toParent: nil) }
        }
        @objc private func exportFolder() {
            guard let c = clickedFolder() else { return }
            parent.onExport(c)
        }
        @objc private func recolorFolder() {
            if let c = clickedFolder() { parent.onRecolorFolder(c) }
        }
        @objc private func deleteFolder() {
            let selected = selectedFolders()
            let clickedInSelection = (outlineView?.clickedRow).map {
                outlineView?.selectedRowIndexes.contains($0) ?? false
            } ?? false
            if selected.count > 1 && clickedInSelection {
                deleteFolders(selected)
            } else if let folder = clickedFolder() {
                deleteFolders([folder])
            }
        }

        @objc func deleteSelection() {
            let folders = selectedFolders()
            if !folders.isEmpty {
                deleteFolders(folders)
                return
            }
            deleteSelectedTags()
        }

        private func deleteFolders(_ folders: [Collection]) {
            let targets = topmostFolders(folders)
            guard !targets.isEmpty else { return }
            let title = targets.count == 1
                ? loc("Delete \"\(targets[0].name)\"?")
                : loc("Delete \(targets.count) folders?")
            let message = loc("The bookmarks inside are kept — they just lose their folder assignment. Subfolders are removed with the folder.")
            guard confirm(title, message) else { return }
            let store = parent.store
            let ids = targets.map(\.id)
            perform {
                try await store.deleteCollections(ids)
            }
        }
        @objc private func recolorTag() {
            if let t = clickedTag() { parent.onRecolorTag(t) }
        }
        @objc private func renameTag() {
            guard let t = clickedTag() else { return }
            if let name = promptText(loc("Rename Tag"), initial: t.name), name != t.name {
                let ts = parent.tagStore
                let bs = parent.bookmarkStore
                perform {
                    try await ts.renameTag(t.id, newName: name)
                    // Reflect the new name on any open bookmark chips immediately.
                    bs.updateTagLocally(Tag(id: t.id, name: name, color: t.color, createdAt: t.createdAt))
                }
            }
        }
        @objc private func deleteTag() {
            guard let t = clickedTag() else { return }
            if confirm(loc("Delete tag \"\(t.name)\"?"), loc("Bookmarks keep their other tags. You can undo this.")) {
                parent.onDeleteTags([t])
            }
        }
        @objc private func deleteSelectedTags() {
            let tags = selectedTags()
            guard !tags.isEmpty else { return }
            let msg = tags.count == 1
                ? loc("Delete tag \"\(tags[0].name)\"?")
                : loc("Delete \(tags.count) tags?")
            if confirm(msg, loc("Bookmarks keep their other tags. You can undo this.")) {
                parent.onDeleteTags(tags)
            }
        }
        @objc private func mergeSelectionInto(_ sender: NSMenuItem) {
            guard let target = sender.representedObject as? Tag else { return }
            let sources = selectedTags().filter { $0.id != target.id }
            requestMerge(sources: sources, target: target)
        }
        @objc private func mergeClickedInto(_ sender: NSMenuItem) {
            guard let target = sender.representedObject as? Tag,
                  let source = clickedTag(), source.id != target.id else { return }
            requestMerge(sources: [source], target: target)
        }
        @objc private func sortTagsByName() {
            AppSettings.shared.tagSortMode = "name"
            Task { @MainActor in self.reload() }
        }
        @objc private func sortTagsByCount() {
            AppSettings.shared.tagSortMode = "count"
            Task { @MainActor in self.reload() }
        }
        @objc private func rebalanceTagColors() {
            let ts = parent.tagStore
            perform { try await ts.rebalanceTagColors() }
        }
        private func requestMerge(sources: [Tag], target: Tag) {
            guard !sources.isEmpty else { return }
            let names = sources.map { "\"\($0.name)\"" }.joined(separator: ", ")
            if confirm(loc("Merge \(names) into \"\(target.name)\"?"),
                       loc("Bookmarks with the merged tags get \"\(target.name)\" instead. This cannot be undone."),
                       button: loc("Merge")) {
                parent.onMergeTags(sources, target)
            }
        }

        /// Name prompt. The primary button says what happens ("Rename",
        /// "Create") and the field starts focused with its text selected, so
        /// typing replaces the old name right away.
        private func promptText(_ title: String, initial: String) -> String? {
            let alert = NSAlert()
            alert.messageText = title
            let tf = NSTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
            tf.stringValue = initial
            tf.placeholderString = loc("Name")
            alert.accessoryView = tf
            alert.addButton(withTitle: initial.isEmpty ? loc("Create") : loc("Rename"))
            alert.addButton(withTitle: loc("Cancel"))
            alert.window.initialFirstResponder = tf
            DispatchQueue.main.async { tf.selectText(nil) }
            let ok = alert.runModal() == .alertFirstButtonReturn
            let value = tf.stringValue.trimmingCharacters(in: .whitespaces)
            return (ok && !value.isEmpty) ? value : nil
        }
        /// Confirmation alert; `button` is the destructive/primary action title
        /// (default Delete — pass something else for non-delete confirmations).
        private func confirm(_ title: String, _ message: String, button: String? = nil) -> Bool {
            let alert = NSAlert()
            alert.messageText = title; alert.informativeText = message
            alert.addButton(withTitle: button ?? loc("Delete"))
            alert.addButton(withTitle: loc("Cancel"))
            return alert.runModal() == .alertFirstButtonReturn
        }

        private func nsColor(hex: String?) -> NSColor {
            if let hex, let c = Color(hex: hex) { return NSColor(c) }
            return .controlAccentColor
        }
    }
}

extension SidebarOutlineView.Coordinator: NSMenuDelegate {
    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        guard let node = clickedNode() else { return }
        switch node.kind {
        case .group(_, let add) where add == .tag:
            // TAGS header: choose how the tag list is ordered.
            let byName = NSMenuItem(title: loc("Sort by Name"), action: #selector(sortTagsByName), keyEquivalent: "")
            byName.state = AppSettings.shared.tagSortMode == "name" ? .on : .off
            let byCount = NSMenuItem(title: loc("Sort by Count"), action: #selector(sortTagsByCount), keyEquivalent: "")
            byCount.state = AppSettings.shared.tagSortMode == "count" ? .on : .off
            menu.addItem(byName)
            menu.addItem(byCount)
            menu.addItem(.separator())
            menu.addItem(withTitle: loc("Fix Duplicate Colors"), action: #selector(rebalanceTagColors), keyEquivalent: "")
        case .folder(let c):
            menu.addItem(withTitle: loc("New Subfolder"), action: #selector(newSubfolder), keyEquivalent: "")
            menu.addItem(withTitle: loc("Rename"), action: #selector(renameFolder), keyEquivalent: "")
            if c.parentId != nil {
                menu.addItem(withTitle: loc("Move to Root"), action: #selector(moveFolderToRoot), keyEquivalent: "")
            }
            menu.addItem(withTitle: loc("Change Color…"), action: #selector(recolorFolder), keyEquivalent: "")
            menu.addItem(withTitle: loc("Export Folder…"), action: #selector(exportFolder), keyEquivalent: "")
            menu.addItem(.separator())
            let selected = selectedFolders()
            let clickedInSelection = (outlineView?.clickedRow).map {
                outlineView?.selectedRowIndexes.contains($0) ?? false
            } ?? false
            if selected.count > 1 && clickedInSelection {
                menu.addItem(withTitle: loc("Delete \(selected.count) folders"), action: #selector(deleteFolder), keyEquivalent: "")
            } else {
                menu.addItem(withTitle: loc("Delete"), action: #selector(deleteFolder), keyEquivalent: "")
            }
        case .tag:
            let sel = selectedTags()
            // Only offer bulk delete when the right-clicked tag is part of the
            // current multi-selection; otherwise act on the clicked tag alone.
            let clickedInSelection = (outlineView?.clickedRow).map {
                outlineView?.selectedRowIndexes.contains($0) ?? false
            } ?? false
            if sel.count > 1 && clickedInSelection {
                // Merge the selection into one of its members: pick the survivor.
                let mergeMenu = NSMenu()
                for target in sel.sorted(by: { $0.name < $1.name }) {
                    let item = NSMenuItem(title: target.name, action: #selector(mergeSelectionInto(_:)), keyEquivalent: "")
                    item.representedObject = target
                    item.target = self
                    mergeMenu.addItem(item)
                }
                let mergeItem = NSMenuItem(title: loc("Merge \(sel.count) Tags Into"), action: nil, keyEquivalent: "")
                mergeItem.submenu = mergeMenu
                menu.addItem(mergeItem)
                menu.addItem(.separator())
                menu.addItem(withTitle: loc("Delete \(sel.count) Tags"), action: #selector(deleteSelectedTags), keyEquivalent: "")
            } else {
                menu.addItem(withTitle: loc("Rename"), action: #selector(renameTag), keyEquivalent: "")
                menu.addItem(withTitle: loc("Change Color…"), action: #selector(recolorTag), keyEquivalent: "")
                // Merge this tag into any other tag (alphabetical, like the sidebar).
                if let clicked = clickedTag() {
                    let others = parent.tagStore.tags
                        .filter { $0.id != clicked.id }
                        .sorted { $0.name < $1.name }
                    if !others.isEmpty {
                        let mergeMenu = NSMenu()
                        for target in others {
                            let item = NSMenuItem(title: target.name, action: #selector(mergeClickedInto(_:)), keyEquivalent: "")
                            item.representedObject = target
                            item.target = self
                            mergeMenu.addItem(item)
                        }
                        let mergeItem = NSMenuItem(title: loc("Merge Into"), action: nil, keyEquivalent: "")
                        mergeItem.submenu = mergeMenu
                        menu.addItem(mergeItem)
                    }
                }
                menu.addItem(.separator())
                menu.addItem(withTitle: loc("Delete"), action: #selector(deleteTag), keyEquivalent: "")
            }
        default:
            return
        }
        for item in menu.items where item.action != nil { item.target = self }
    }
}

// MARK: - Cells

/// Section header with explicit folder expansion controls and an add button.
final class GroupCellView: NSTableCellView {
    private let label = NSTextField(labelWithString: "")
    private let add = NSButton()
    private let expand = NSButton()
    private let collapse = NSButton()
    override init(frame: NSRect) {
        super.init(frame: frame)
        label.font = .systemFont(ofSize: 11, weight: .semibold)
        label.textColor = .secondaryLabelColor
        label.translatesAutoresizingMaskIntoConstraints = false
        add.bezelStyle = .inline
        add.isBordered = false
        add.image = NSImage(systemSymbolName: "plus", accessibilityDescription: "Add")
        add.imagePosition = .imageOnly
        add.contentTintColor = .secondaryLabelColor
        add.translatesAutoresizingMaskIntoConstraints = false
        for (button, symbol, title) in [
            (expand, "chevron.down", "Expand all folders"),
            (collapse, "chevron.up", "Collapse all folders"),
        ] {
            button.bezelStyle = .inline
            button.isBordered = false
            button.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
            button.imagePosition = .imageOnly
            button.contentTintColor = .secondaryLabelColor
            let localizedTitle = AppSettings.shared.localized(String.LocalizationValue(stringLiteral: title))
            button.toolTip = localizedTitle
            button.setAccessibilityLabel(localizedTitle)
            button.translatesAutoresizingMaskIntoConstraints = false
            addSubview(button)
        }
        addSubview(label); addSubview(add)
        NSLayoutConstraint.activate([
            label.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 4),
            label.centerYAnchor.constraint(equalTo: centerYAnchor),
            add.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -6),
            add.centerYAnchor.constraint(equalTo: centerYAnchor),
            expand.trailingAnchor.constraint(equalTo: collapse.leadingAnchor, constant: -4),
            collapse.trailingAnchor.constraint(equalTo: add.leadingAnchor, constant: -8),
            expand.centerYAnchor.constraint(equalTo: centerYAnchor),
            collapse.centerYAnchor.constraint(equalTo: centerYAnchor),
            expand.widthAnchor.constraint(equalToConstant: 22),
            collapse.widthAnchor.constraint(equalToConstant: 22),
            expand.heightAnchor.constraint(equalToConstant: 24),
            collapse.heightAnchor.constraint(equalToConstant: 24),
        ])
    }
    required init?(coder: NSCoder) { fatalError() }
    func configure(title: String, showAdd: Bool, target: AnyObject, action: Selector,
                   showFolderControls: Bool, expandAction: Selector, collapseAction: Selector) {
        // Title case, as in macOS 11+ sidebars; all caps reads as shouting.
        label.stringValue = title
        add.isHidden = !showAdd
        add.target = target; add.action = action
        expand.isHidden = !showFolderControls
        collapse.isHidden = !showFolderControls
        expand.target = target; expand.action = expandAction
        collapse.target = target; collapse.action = collapseAction
    }
}

/// Item row: tinted symbol + name + trailing count.
final class ItemCellView: NSTableCellView {
    private let icon = NSImageView()
    private let name = NSTextField(labelWithString: "")
    private let count = NSTextField(labelWithString: "")
    override init(frame: NSRect) {
        super.init(frame: frame)
        icon.translatesAutoresizingMaskIntoConstraints = false
        name.lineBreakMode = .byTruncatingTail
        name.translatesAutoresizingMaskIntoConstraints = false
        count.font = .monospacedDigitSystemFont(ofSize: 11, weight: .regular)
        count.textColor = .secondaryLabelColor
        count.translatesAutoresizingMaskIntoConstraints = false
        addSubview(icon); addSubview(name); addSubview(count)
        // Registered as the cell's image view and text field so the source
        // list scales the icon and font with the sidebar size setting.
        imageView = icon
        textField = name
        NSLayoutConstraint.activate([
            icon.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 2),
            icon.centerYAnchor.constraint(equalTo: centerYAnchor),
            icon.widthAnchor.constraint(greaterThanOrEqualToConstant: 16),
            name.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: 6),
            name.centerYAnchor.constraint(equalTo: centerYAnchor),
            count.leadingAnchor.constraint(greaterThanOrEqualTo: name.trailingAnchor, constant: 6),
            count.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -6),
            count.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
        name.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    }
    required init?(coder: NSCoder) { fatalError() }
    func configure(symbol: String, tint: NSColor, name: String, count: Int) {
        icon.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
        icon.contentTintColor = tint
        self.name.stringValue = name
        self.count.stringValue = count > 0 ? count.formatted() : ""
    }
}

/// Tag row: color dot + name.
final class TagCellView: NSTableCellView {
    private let dot = NSView()
    private let name = NSTextField(labelWithString: "")
    private let count = NSTextField(labelWithString: "")
    override init(frame: NSRect) {
        super.init(frame: frame)
        dot.wantsLayer = true
        dot.layer?.cornerRadius = 5
        dot.translatesAutoresizingMaskIntoConstraints = false
        name.lineBreakMode = .byTruncatingTail
        name.translatesAutoresizingMaskIntoConstraints = false
        count.font = .monospacedDigitSystemFont(ofSize: 11, weight: .regular)
        count.textColor = .secondaryLabelColor
        count.translatesAutoresizingMaskIntoConstraints = false
        addSubview(dot); addSubview(name); addSubview(count)
        textField = name
        NSLayoutConstraint.activate([
            dot.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 5),
            dot.centerYAnchor.constraint(equalTo: centerYAnchor),
            dot.widthAnchor.constraint(equalToConstant: 10),
            dot.heightAnchor.constraint(equalToConstant: 10),
            name.leadingAnchor.constraint(equalTo: dot.trailingAnchor, constant: 8),
            name.centerYAnchor.constraint(equalTo: centerYAnchor),
            count.leadingAnchor.constraint(greaterThanOrEqualTo: name.trailingAnchor, constant: 6),
            count.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -6),
            count.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
        name.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    }
    required init?(coder: NSCoder) { fatalError() }
    func configure(name: String, color: NSColor, count: Int) {
        self.name.stringValue = name
        dot.layer?.backgroundColor = color.cgColor
        self.count.stringValue = count > 0 ? count.formatted() : ""
    }
}
