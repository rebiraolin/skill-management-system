import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import {
  Table,
  TableHeader,
  TableBody,
  TableRow,
  TableHead,
  TableCell,
} from "@/components/ui/table";
import {
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogCancel,
  AlertDialogAction,
} from "@/components/ui/alert-dialog";
import Icon from "../common/Icon";
import SearchInput from "../common/SearchInput";
import Pagination from "../common/Pagination";
import { Toolbar } from "../common/Toolbar";
import { pushToast } from "../common/toast";
import { apiGetBlob } from "../../api/client";

const STATUS_FILTER_OPTIONS = [
  ["all", "All statuses"],
  ["active", "Active"],
  ["inactive", "Inactive"],
];
const SORT_OPTIONS = [
  ["name", "Sort: Name"],
  ["key", "Sort: Key"],
  ["status", "Sort: Status"],
];
const PAGE_SIZE = 5;

export default function RolesManagement({
  roles,
  filteredRoles,
  busyKey,
  query,
  onQuery,
  filter,
  onFilter,
  sort,
  onSort,
  onToggleRole,
}) {
  // Pending deactivation target; activation needs no confirmation.
  const [pendingDeactivate, setPendingDeactivate] = useState(null);
  const [jdLoading, setJdLoading] = useState("");

  /* The bucket is private, so the backend proxies the JD; open the bytes
     in a new tab like the employee role sheet does. */
  const openJd = async (role) => {
    if (jdLoading) return;
    setJdLoading(role.id);
    try {
      const blob = await apiGetBlob(`/analysis/roles/${role.id}/document`);
      const url = URL.createObjectURL(blob);
      const win = window.open(url, "_blank", "noopener");
      if (!win) {
        // Popup blocked: fall back to a real link click (user gesture).
        const link = document.createElement("a");
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener";
        link.click();
      }
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (err) {
      pushToast("error", `Could not open the job description: ${err.message}`);
    } finally {
      setJdLoading("");
    }
  };
  const [page, setPage] = useState(1);
  const pageCount = Math.max(1, Math.ceil(filteredRoles.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);
  const visibleRoles = filteredRoles.slice(
    (currentPage - 1) * PAGE_SIZE,
    currentPage * PAGE_SIZE,
  );
  return (
    <Card className="gap-0 py-0">
      <CardHeader className="flex flex-row items-center justify-between border-b py-3.5">
        <CardTitle className="flex items-center gap-2 text-base">
          <Icon name="role" size={15} /> Roles
        </CardTitle>
      </CardHeader>
      <Toolbar
        meta={`${filteredRoles.length === roles.length ? `${roles.length} roles` : `${filteredRoles.length} of ${roles.length}`}`}
      >
        <SearchInput
          value={query}
          onChange={onQuery}
          placeholder="Search name or key..."
          ariaLabel="Search name or key"
          wrapperClassName="w-auto flex-none min-w-[260px] max-w-[360px] lg:w-[320px]"
        />
        <Select
          selectedKey={filter}
          onSelectionChange={onFilter}
          aria-label="Filter by status"
        >
          <SelectTrigger className="h-8 w-[145px] shrink-0">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {STATUS_FILTER_OPTIONS.map(([value, label]) => (
              <SelectItem key={value} id={value}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select
          selectedKey={sort}
          onSelectionChange={onSort}
          aria-label="Sort roles"
        >
          <SelectTrigger className="h-8 w-[145px] shrink-0">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {SORT_OPTIONS.map(([value, label]) => (
              <SelectItem key={value} id={value}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Toolbar>
      <div className="px-6 pb-4 pt-3">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Role name</TableHead>
              <TableHead>Role key</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="text-right">Action</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {visibleRoles.map((role) => (
              <TableRow key={role.id}>
                <TableCell>{role.name}</TableCell>
                <TableCell>
                  <code className="rounded bg-muted px-1.5 py-0.5 text-xs">
                    {role.role_key}
                  </code>
                </TableCell>
                <TableCell>
                  <Badge variant={role.is_active ? "success" : "secondary"}>
                    {role.is_active ? "Active" : "Inactive"}
                  </Badge>
                </TableCell>
                <TableCell className="text-right">
                  <span className="inline-flex items-center justify-end gap-1.5">
                    {role.source_document_id && (
                      <Button
                        variant="ghost"
                        size="icon"
                        className="size-7 text-muted-foreground"
                        disabled={jdLoading === role.id}
                        onClick={() => openJd(role)}
                        title="Open the job description"
                        aria-label={`Open the job description for ${role.name}`}
                      >
                        <Icon name="file" size={14} />
                      </Button>
                    )}
                    <Button
                    variant="outline"
                    size="sm"
                    disabled={busyKey === `role:${role.id}`}
                    onClick={() =>
                      role.is_active
                        ? setPendingDeactivate(role)
                        : onToggleRole(role)
                    }
                  >
                    {busyKey === `role:${role.id}` ? (
                      <span className="inline-flex items-center gap-1.5">
                        <span className="h-2 w-2 animate-pulse rounded-full bg-current" />{" "}
                        Saving…
                      </span>
                    ) : role.is_active ? (
                      <>
                        <Icon name="close" size={11} /> Deactivate
                      </>
                    ) : (
                      <>
                        <Icon name="check" size={11} /> Activate
                      </>
                    )}
                    </Button>
                  </span>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      <Pagination
        page={currentPage}
        pageCount={pageCount}
        onPage={(next) => {
          setPage(next);
          setPendingDeactivate(null);
        }}
      />

      <AlertDialogContent
        aria-label="Confirm role deactivation"
        isOpen={Boolean(pendingDeactivate)}
        onOpenChange={(open) => !open && setPendingDeactivate(null)}
      >
        <AlertDialogHeader>
          <AlertDialogTitle>
            Deactivate role “{pendingDeactivate?.name}”?
          </AlertDialogTitle>
          <AlertDialogDescription>
            It disappears from role pickers and target-role selection until
            reactivated. Existing references are kept.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            slot="close"
            onPress={() => {
              if (!pendingDeactivate) return;
              onToggleRole(pendingDeactivate);
              setPendingDeactivate(null);
            }}
          >
            Deactivate
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </Card>
  );
}
