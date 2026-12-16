import { useNavigate } from "react-router";
import { getSkillCategories, getSkills } from "../api";
import { type LoadCategories, PAGE_SIZE, type SearchSkills, SkillLibrary } from "../components/SkillLibrary";

const apiSearch: SearchSkills = ({ q, ...rest }, offset, signal) =>
  getSkills(q, PAGE_SIZE, signal, { ...rest, offset });
const apiCategories: LoadCategories = (signal) => getSkillCategories(signal);

type Props = { search?: SearchSkills; loadCategories?: LoadCategories };

/** Every skill in the catalog. Picking one starts a new chat with it. */
export function LibraryPage({ search = apiSearch, loadCategories = apiCategories }: Props) {
  const navigate = useNavigate();
  return (
    <div className="library">
      <h1>Library</h1>
      <SkillLibrary
        search={search}
        loadCategories={loadCategories}
        onPick={(skill) => navigate("/test", { state: { skill } })}
      />
    </div>
  );
}
