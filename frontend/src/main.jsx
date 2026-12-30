import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Navigate, Outlet, Route, Routes, useParams } from 'react-router-dom';
import { MotionConfig } from 'motion/react';
import { AppShell, CollegeHeader, Waiting } from './components/shell.jsx';
import { Boundary, Empty, Notice, Toasts } from './components/ui.jsx';
import { Activation, Home, LoginRoute, Recovery, StaffSetup } from './pages/access.jsx';
import { AdminAccounts, AdminAssignments, AdminAudit, AdminExplorer, AdminHome, AdminInvitations, AdminLayout, AdminSemester, AdminSettings, AdminStaff, AdminStudent } from './pages/admin.jsx';
import { MissingWorkspacePage, Notifications, Profile } from './pages/shared.jsx';
import { StudentApplication, StudentApplications, StudentDashboard, StudentFine, StudentFines, StudentSemester, StudentSemesters } from './pages/student.jsx';
import { PdfPermissions, ReviewIndex, SignatureSettings, StaffDashboard, StaffDirectory, StaffFolder, StaffFolders, StaffPayment, StaffPayments,
  StaffReview, StaffReviews, StaffSemester, StaffStudent, UnassignedReviews } from './pages/staff.jsx';
import { SessionProvider, useSession } from './session.jsx';
import './styles/base.css';
import './styles/portal.css';

function Guard({ role }) {
  const session = useSession();
  if (session.pending) return <Waiting />;
  if (session.error) return <main className="content" id="main-content"><Notice error={session.error} /></main>;
  if (!session.actor) return <Navigate to={`/login/${role}`} replace />;
  if (session.actor.setupRequired) return <Navigate to="/staff/department" replace />;
  if (session.actor.role !== role) return <Navigate to={'/' + session.actor.role} replace />;
  return <AppShell />;
}

function LegacyLogin() {
  const { role } = useParams();
  return <Navigate to={`/login/${role}`} replace />;
}

function Layout() {
  return <><CollegeHeader /><Outlet /></>;
}

function App() {
  return <Routes>
    <Route element={<Layout />}>
      <Route index element={<Home />} />
      <Route path="login/:role" element={<LoginRoute />} />
      <Route path=":role/login" element={<LegacyLogin />} />
      <Route path="activate" element={<Activation />} />
      <Route path="recover" element={<Recovery />} />
      <Route path="staff/department" element={<StaffSetup />} />
      <Route path="admin" element={<Guard role="admin" />}>
        <Route element={<AdminLayout />}>
          <Route index element={<AdminHome />} />
          <Route path="explorer/*" element={<AdminExplorer />} />
          <Route path="accounts" element={<AdminAccounts />} />
          <Route path="staff" element={<AdminStaff />} />
          <Route path="invitations" element={<AdminInvitations />} />
          <Route path="assignments" element={<AdminAssignments />} />
          <Route path="settings" element={<AdminSettings />} />
          <Route path="audit" element={<AdminAudit />} />
          <Route path="students/:id" element={<AdminStudent />} />
          <Route path="semesters/:id" element={<AdminSemester />} />
          <Route path="profile" element={<Profile />} />
          <Route path="notifications" element={<Notifications />} />
          <Route path="*" element={<MissingWorkspacePage />} />
        </Route>
      </Route>
      <Route path="student" element={<Guard role="student" />}>
        <Route index element={<StudentDashboard />} />
        <Route path="applications" element={<StudentApplications />} />
        <Route path="applications/:id" element={<StudentApplication />} />
        <Route path="payments" element={<StudentFines />} />
        <Route path="payments/:id" element={<StudentFine />} />
        <Route path="semesters" element={<StudentSemesters />} />
        <Route path="semesters/:id" element={<StudentSemester />} />
        <Route path="profile" element={<Profile />} />
        <Route path="notifications" element={<Notifications />} />
        <Route path="*" element={<MissingWorkspacePage />} />
      </Route>
      {['faculty','hod'].map(role => <Route key={role} path={role} element={<Guard role={role}/>}>
        <Route index element={<StaffDashboard/>}/>
        <Route path="classes" element={<StaffFolders/>}/>
        <Route path="classes/:id" element={<StaffFolder/>}/>
        <Route path="classes/:id/students/:student" element={<StaffStudent scope="classes"/>}/>
        <Route path="semesters/:id" element={<StaffSemester/>}/>
        <Route path="reviews" element={<ReviewIndex/>}/>
        <Route path="reviews/:stage" element={<StaffReviews/>}/>
        <Route path="reviews/:stage/:id" element={<StaffReview/>}/>
        <Route path="signature" element={<SignatureSettings/>}/>
        <Route path="profile" element={<Profile/>}/>
        <Route path="notifications" element={<Notifications/>}/>
        {role==='faculty'?<>
          <Route path="classes/:id/pdf-permissions" element={<PdfPermissions/>}/>
          <Route path="groups" element={<StaffFolders group/>}/>
          <Route path="groups/:id" element={<StaffFolder group/>}/>
          <Route path="groups/:id/students/:student" element={<StaffStudent scope="groups"/>}/>
          <Route path="records" element={<StaffDirectory/>}/>
          <Route path="records/:id" element={<StaffStudent/>}/>
          <Route path="payments" element={<Navigate to="/faculty/payments/advisor" replace/>}/>
          <Route path="payments/:stage" element={<StaffPayments/>}/>
          <Route path="payments/:stage/:id" element={<StaffPayment/>}/>
        </>:<>
          <Route path="students" element={<StaffDirectory/>}/>
          <Route path="students/:id" element={<StaffStudent/>}/>
          <Route path="faculty" element={<StaffDirectory faculty/>}/>
          <Route path="unassigned" element={<UnassignedReviews/>}/>
        </>}
        <Route path="*" element={<MissingWorkspacePage/>}/>
      </Route>)}
      <Route path="*" element={<main className="content" id="main-content"><Empty title="This page could not be found" /></main>} />
    </Route>
  </Routes>;
}

createRoot(document.getElementById('root')).render(<StrictMode><Boundary><MotionConfig reducedMotion="user">
  <BrowserRouter><SessionProvider><Toasts><App /></Toasts></SessionProvider></BrowserRouter>
</MotionConfig></Boundary></StrictMode>);
