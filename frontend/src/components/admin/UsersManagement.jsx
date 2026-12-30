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

const USER_TYPES = ["employee", "lnd", "admin"];
const TYPE_FILTER_OPTIONS = [
  ["all", "All types"],
  ["employee", "Employees"],
  ["lnd", "L&D"],
  ["admin", "Admins"],
];
const SORT_OPTIONS = [
  ["name", "Sort: Name"],
  ["email", "Sort: Email"],
  ["type", "Sort: Type"],
];
const PAGE_SIZE = 5;

export default function UsersManagement({
  users,
  filteredUsers,
  draftTypes,
  setDraftTypes,
  busyKey,
  query,
  onQuery,
  filter,
  onFilter,
  sort,
  onSort,
  onUpdateUserType,
  clearMessages,
  bannedById = {},
  currentUserId,
  onToggleBan,
  onCreateUser,
}) {
  const [page, setPage] = useState(1);
  // Pending deactivation target; activation needs no confirmation.
  const [pendingDeactivate, setPendingDeactivate] = useState(null);
  const pageCount = Math.max(1, Math.ceil(filteredUsers.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);
  const visibleUsers = filteredUsers.slice(
    (currentPage - 1) * PAGE_SIZE,
    currentPage * PAGE_SIZE,
  );
  return (
    <Card className="gap-0 py-0">
      <CardHeader className="flex flex-row items-center justify-between border-b py-3.5">
        <CardTitle className="flex items-center gap-2 text-base">
          <Icon name="users" size={15} /> Users
        </CardTitle>
      </CardHeader>
      <Toolbar
        meta={`${filteredUsers.length === users.length ? `${users.length} accounts` : `${filteredUsers.length} of ${users.length}`}`}
      >
        {onCreateUser && (
          <Button size="sm" onClick={onCreateUser} className="mr-auto">
            <Icon name="userPlus" size={12} /> Create user
          </Button>
        )}
        <SearchInput
          value={query}
          onChange={onQuery}
          placeholder="Search name or email..."
          ariaLabel="Search name or email"
          wrapperClassName="w-auto flex-none min-w-[260px] max-w-[360px] lg:w-[320px]"
        />
        <Select
          selectedKey={filter}
          onSelectionChange={onFilter}
          aria-label="Filter by user type"
        >
          <SelectTrigger className="h-8 w-[150px] shrink-0">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {TYPE_FILTER_OPTIONS.map(([value, label]) => (
              <SelectItem key={value} id={value}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select
          selectedKey={sort}
          onSelectionChange={onSort}
          aria-label="Sort users"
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
              <TableHead>Full name</TableHead>
              <TableHead>Email</TableHead>
              <TableHead>User type</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="text-right">Action</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {visibleUsers.map((user) => {
              const banned = Boolean(bannedById[user.id]);
              const isSelf = user.id === currentUserId;
              const banBusy = busyKey === `ban:${user.id}`;
              return (
                <TableRow key={user.id}>
                  <TableCell>{user.full_name || "Not set"}</TableCell>
                  <TableCell>{user.email}</TableCell>
                  <TableCell>
                    <Select
                      selectedKey={draftTypes[user.id] || user.user_type}
                      onSelectionChange={(key) => {
                        clearMessages();
                        setDraftTypes((c) => ({ ...c, [user.id]: key }));
                      }}
                      aria-label={`User type for ${user.full_name || user.email}`}
                    >
                      <SelectTrigger className="h-8 min-w-[130px]">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {USER_TYPES.map((type) => (
                          <SelectItem key={type} id={type}>
                            {type}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </TableCell>
                  <TableCell>
                    <Badge variant={banned ? "destructive" : "success"}>
                      {banned ? "Deactivated" : "Active"}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-right">
                    <span className="inline-flex justify-end gap-1.5">
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={
                          busyKey === `user:${user.id}` ||
                          draftTypes[user.id] === user.user_type
                        }
                        onClick={() => onUpdateUserType(user)}
                      >
                        {busyKey === `user:${user.id}` ? (
                          <span className="inline-flex items-center gap-1.5">
                            <span className="h-2 w-2 animate-pulse rounded-full bg-foreground" />{" "}
                            Updating…
                          </span>
                        ) : (
                          <>
                            <Icon name="check" size={11} /> Update
                          </>
                        )}
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={banBusy || isSelf}
                        title={
                          isSelf
                            ? "You cannot deactivate your own account"
                            : undefined
                        }
                        onClick={() =>
                          banned
                            ? onToggleBan(user)
                            : setPendingDeactivate(user)
                        }
                      >
                        {banBusy ? (
                          <span className="inline-flex items-center gap-1.5">
                            <span className="h-2 w-2 animate-pulse rounded-full bg-current" />{" "}
                            Saving…
                          </span>
                        ) : banned ? (
                          <>
                            <Icon name="check" size={11} /> Activate
                          </>
                        ) : (
                          <>
                            <Icon name="close" size={11} /> Deactivate
                          </>
                        )}
                      </Button>
                    </span>
                  </TableCell>
                </TableRow>
              );
            })}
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
        aria-label="Confirm account deactivation"
        isOpen={Boolean(pendingDeactivate)}
        onOpenChange={(open) => !open && setPendingDeactivate(null)}
      >
        <AlertDialogHeader>
          <AlertDialogTitle>
            Deactivate{" "}
            {pendingDeactivate?.full_name || pendingDeactivate?.email}?
          </AlertDialogTitle>
          <AlertDialogDescription>
            They will no longer be able to log in until reactivated. Their
            profile and skills are kept.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            slot="close"
            onPress={() => {
              if (!pendingDeactivate) return;
              onToggleBan(pendingDeactivate);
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
